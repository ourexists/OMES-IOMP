package com.ourexists.omes.device.task;

import com.ourexists.omes.device.service.EquipRecordOnlineService;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.util.Date;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * 首页「今日在线」不在请求里扫描在线区间，改为读汇总表。
 * 这里按在线区间重算最近一个自然日（跨过整点时带上前一天）的 10 分钟桶。
 */
@Slf4j
@Component
public class EquipOnlineBucketCountJob {

    /** 与接口 Jackson 时区一致，保证汇总桶和首页传入的 startDate 落在同一天。 */
    private static final ZoneId ZONE = ZoneId.of("GMT+8");

    private final AtomicBoolean running = new AtomicBoolean();

    @Autowired
    private EquipRecordOnlineService equipRecordOnlineService;

    /**
     * 启动后由时序表初始化触发一次，之后大约每两分钟补算。
     */
    public void refreshRecent() {
        if (!running.compareAndSet(false, true)) {
            return;
        }
        try {
            ZonedDateTime now = ZonedDateTime.now(ZONE);
            ZonedDateTime start = now.minusHours(1).toLocalDate().atStartOfDay(ZONE);
            Date startDate = Date.from(start.toInstant());
            Date endDate = Date.from(now.toInstant());
            long began = System.currentTimeMillis();
            equipRecordOnlineService.rebuildOnlineBucketCount(startDate, endDate);
            long cost = System.currentTimeMillis() - began;
            if (cost >= 5_000) {
                log.info("今日在线 10 分钟汇总已更新，耗时 {} ms", cost);
            } else {
                log.debug("今日在线 10 分钟汇总已更新，耗时 {} ms", cost);
            }
        } catch (RuntimeException ex) {
            log.error("今日在线 10 分钟汇总更新失败", ex);
        } finally {
            running.set(false);
        }
    }

    @Scheduled(fixedDelay = 120_000, initialDelay = 90_000)
    public void scheduledRefresh() {
        refreshRecent();
    }
}
