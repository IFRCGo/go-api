import logging

from django.core.management.base import BaseCommand

from main.lock import RedisLockKey, redis_lock
from main.sentry import SentryMonitor, sentry_cron_monitor
from spark.fabric.run import pull_from_fabric

logger = logging.getLogger(__name__)

LOCK_EXPIRE = 60 * 60


class Command(BaseCommand):
    help = "Pull SPARK data from Fabric (logistics_gold) and rebuild the SPARK module tables"

    @sentry_cron_monitor(SentryMonitor.PULL_SPARK_DATA_FROM_FABRIC)
    def handle(self, *args, **kwargs):
        with redis_lock(key=RedisLockKey.SPARK_FABRIC_PULL, id="all", lock_expire=LOCK_EXPIRE) as acquired:
            if not acquired:
                logger.warning("SPARK Fabric pull is already running, skipping this run")
                return
            try:
                pull_from_fabric()
            except Exception:
                # Not logger.error: the re-raised exception is already the Sentry event
                logger.warning("SPARK Fabric pull failed, previous data kept")
                raise
