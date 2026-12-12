"""真实 MCP stdio 调用；数据为固定教学库存，非实时外部库存。"""
import asyncio
from pathlib import Path
import sys


if "--server" in sys.argv:
    from mcp.server.fastmcp import FastMCP
    mcp=FastMCP("classroom-readonly")

    @mcp.tool()
    def inventory_search(category: str, min_qty: int = 1) -> dict:
        """检索固定课堂库存；不含下单、批准或数据库写工具。"""
        if min_qty<1:raise ValueError("min_qty必须大于0")
        rows=[{"id":"DEMO-PRINTER","category":"打印机","stock":12,"source":"FIXED_TEACHING_DATA"}]
        return {"items":[r for r in rows if r["category"]==category and r["stock"]>=min_qty],
                "mode":"fixed_teaching_inventory"}
    mcp.run(transport="stdio")
else:
    async def main():
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        params=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).resolve()),"--server"])
        async with stdio_client(params) as (read,write):
            async with ClientSession(read,write) as session:
                await session.initialize()
                names=[t.name for t in (await session.list_tools()).tools]
                assert names==["inventory_search"],names
                result=await session.call_tool("inventory_search",{"category":"打印机","min_qty":10})
                assert not result.isError
                print("工具列表：",names)
                print("真实协议响应：",[c.text for c in result.content if c.type=="text"])
                bad=await session.call_tool("inventory_search",{"category":"打印机","min_qty":0})
                assert bad.isError
                print("非法数量被工具拒绝：",bad.isError)
                print("协议接线已验证；本例不实现企业用户鉴权，正式项目须经受控工具注册表。")
    if __name__=="__main__":
        try:asyncio.run(main())
        except Exception as exc:
            print(f"MCP失败：{exc}\n解释器：{sys.executable}\n同环境执行 python -m pip install -r requirements.txt",file=sys.stderr)
            raise SystemExit(1)
