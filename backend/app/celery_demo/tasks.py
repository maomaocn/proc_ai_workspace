import time

from celery.utils.log import get_task_logger

from app.celery_demo.celery_app import celery_app

logger = get_task_logger(__name__)


@celery_app.task(bind=True)
def add(self, x, y):
    """计算两个数字的和"""
    time.sleep(10)
    return x + y


@celery_app.task
def process_file(filename):
    """模拟文件处理"""

    print(f"开始处理文件：{filename}")

    # 模拟耗时操作
    time.sleep(10)

    print("文件处理完成")

    return {"filename": filename, "status": "success"}


@celery_app.task
def log_heartbeat() -> dict[str, str]:
    logger.info("定时心跳正常")
    return {"status": "ok"}


@celery_app.task
def simulate_daily_procurement_report() -> dict[str, str]:
    report_date = celery_app.now().date().isoformat()
    logger.info("模拟生成采购日报，日期 %s", report_date)
    return {"status": "simulated", "report_date": report_date}


@celery_app.task
def simulate_quote_expiry_reminder(lookahead_days: int) -> dict[str, str | int]:
    logger.info("模拟检查未来 %s 天内到期的报价", lookahead_days)
    return {"status": "simulated", "lookahead_days": lookahead_days}
