"""字符级 LSTM：读取 UTF-8 文本，训练后生成含提示词在内不超过 50 字的文本。"""
import argparse
import json
from pathlib import Path

import torch
from torch import nn
from torch.utils.data import DataLoader, Dataset


class TextDataset(Dataset):
    def __init__(self, text, seq_len):
        # 按字符建立词表，中文无需另外安装分词工具。
        self.chars = sorted(set(text))
        self.stoi = {ch: i for i, ch in enumerate(self.chars)}
        self.ids = torch.tensor([self.stoi[ch] for ch in text], dtype=torch.long)
        self.seq_len = seq_len

    def __len__(self):
        return max(0, len(self.ids) - self.seq_len)

    def __getitem__(self, i):
        # 每个位置预测其下一个字符，目标序列向后移动一位。
        return self.ids[i:i + self.seq_len], self.ids[i + 1:i + self.seq_len + 1]


class TextLSTM(nn.Module):
    def __init__(self, vocab_size, embedding_dim=64, hidden_dim=128):
        super().__init__()
        self.embedding = nn.Embedding(vocab_size, embedding_dim)
        self.lstm = nn.LSTM(embedding_dim, hidden_dim, batch_first=True)
        self.output = nn.Linear(hidden_dim, vocab_size)

    def forward(self, x, state=None):
        x, state = self.lstm(self.embedding(x), state)
        return self.output(x), state  # logits: [batch, length, vocab_size]


@torch.no_grad()
def generate(model, data, prompt, max_chars=50, temperature=0.0):
    model.eval()
    if not prompt or any(ch not in data.stoi for ch in prompt):
        raise ValueError("提示词不能为空，且每个字符都必须出现在训练文本中。")
    if not len(prompt) < max_chars <= 50:
        raise ValueError("需满足：提示词长度 < max_chars <= 50。")
    if temperature < 0:
        raise ValueError("temperature 必须大于或等于 0。")
    device = next(model.parameters()).device
    x = torch.tensor([[data.stoi[ch] for ch in prompt]], device=device)
    result, state = prompt, None
    while len(result) < max_chars:
        logits, state = model(x, state)
        scores = logits[0, -1]
        if temperature == 0:
            index = int(scores.argmax())  # 贪心解码，便于复现教学结果。
        else:
            probs = torch.softmax(scores / temperature, dim=-1)
            index = int(torch.multinomial(probs, 1).item())
        ch = data.chars[index]
        result += ch
        if ch in "。！？" and len(result) >= min(20, max_chars):
            break
        # 提示词只输入一次；后续只输入新字符，并传递 LSTM 状态。
        x = torch.tensor([[index]], device=device)
    return result


@torch.no_grad()
def evaluate(model, loader, criterion, device):
    model.eval()
    total_loss, count = 0.0, 0
    for x, y in loader:
        logits, _ = model(x.to(device))
        loss = criterion(logits.reshape(-1, logits.size(-1)), y.to(device).reshape(-1))
        total_loss += loss.item() * y.numel()
        count += y.numel()
    return total_loss / count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text", type=Path, default=Path(__file__).with_name("corpus.txt"))
    parser.add_argument("--prompt", default="夜色渐深，")
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--seq-len", type=int, default=32)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=0.003)
    parser.add_argument("--max-chars", type=int, default=50)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--device", default="cpu", help="例如 cpu、cuda、mps")
    parser.add_argument("--report", type=Path, help="可选：保存训练指标和生成文本为 JSON")
    args = parser.parse_args()
    if min(args.epochs, args.seq_len, args.batch_size) < 1 or args.lr <= 0:
        parser.error("epochs、seq-len、batch-size 和 lr 必须为正数。")
    torch.manual_seed(42)
    torch.set_num_threads(1)  # 小规模 CPU 示例使用一个线程。
    device = torch.device(args.device)

    # 数据预处理：读取自定义文件，去掉空白，保留中文和标点。
    text = "".join(args.text.read_text(encoding="utf-8-sig").split())
    data = TextDataset(text, args.seq_len)
    if not len(data):
        raise ValueError("语料长度必须大于 seq-len，请增加文本或缩短序列。")
    loader = DataLoader(data, batch_size=args.batch_size, shuffle=True)
    eval_loader = DataLoader(data, batch_size=args.batch_size, shuffle=False)
    model = TextLSTM(len(data.chars)).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)
    criterion = nn.CrossEntropyLoss()  # 直接接收 logits，无需先做 softmax。
    initial_loss = evaluate(model, eval_loader, criterion, device)
    before = generate(model, data, args.prompt, args.max_chars, args.temperature)
    print(f"语料字符数={len(text)}，词表大小={len(data.chars)}，初始损失={initial_loss:.4f}")
    print("训练前：", before)

    # 训练循环：每个 batch 包含独立窗口，不传递跨 batch 隐藏状态。
    for epoch in range(1, args.epochs + 1):
        model.train()
        total_loss, count = 0.0, 0
        for x, y in loader:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad()
            logits, _ = model(x)
            loss = criterion(logits.reshape(-1, logits.size(-1)), y.reshape(-1))
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()
            total_loss += loss.item() * y.numel()
            count += y.numel()
        if epoch == 1 or epoch % 10 == 0 or epoch == args.epochs:
            print(f"Epoch {epoch:3d}/{args.epochs}, loss={total_loss / count:.4f}")

    final_loss = evaluate(model, eval_loader, criterion, device)
    after = generate(model, data, args.prompt, args.max_chars, args.temperature)
    report = dict(torch_version=torch.__version__, epochs=args.epochs,
                  corpus_chars=len(text), vocab_size=len(data.chars),
                  initial_train_loss=initial_loss, final_train_loss=final_loss,
                  before=before, after=after, generated_chars=len(after))
    print(f"最终训练损失：{final_loss:.4f}")
    print(f"训练后（共 {len(after)} 字，含提示词和标点）：{after}")
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
