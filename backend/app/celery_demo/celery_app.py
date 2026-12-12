from celery import Celery
from celery.schedules import crontab

# 创建 Celery 实例
celery_app = Celery(
    "my_project",
    # Redis 作为消息代理
    broker="redis://127.0.0.1:6379/7",
    # Redis 作为结果存储
    backend="redis://127.0.0.1:6379/8",
    include=["app.celery_demo.tasks"],
)

# Celery 配置
celery_app.conf.update(
    # 任务序列化格式
    task_serializer="json",
    # 结果序列化格式
    result_serializer="json",
    # 允许接收的消息格式
    accept_content=["json"],
    # 时区
    timezone="Asia/Shanghai",
    # 启用 UTC 时间
    enable_utc=True,
    # 结果保存时间：1小时
    result_expires=3600,
    # 任务执行后才确认消息
    task_acks_late=True,
    beat_schedule={
        # "demo-heartbeat-every-10-seconds": {
        #     "task": "app.celery_demo.tasks.log_heartbeat",
        #     "schedule": 10.0,
        # },
        "demo-daily-procurement-report": {
            "task": "app.celery_demo.tasks.simulate_daily_procurement_report",
            "schedule": crontab(hour=9, minute=0),
        },
        "demo-weekday-quote-reminder": {
            "task": "app.celery_demo.tasks.simulate_quote_expiry_reminder",
            "schedule": crontab(day_of_week="mon-fri", hour=17, minute=2),
            "kwargs": {"lookahead_days": 2},
        },
    },
)
