package com.ourexists.omes.portal.device.ts;

import com.ourexists.omes.device.task.EquipOnlineBucketCountJob;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.annotation.Order;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.sql.Timestamp;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.List;

/**
 * 设备/场景采集和状态记录是时序表。已有库不会重跑 data.sql，启动时统一补 hypertable、索引和压缩策略。
 */
@Slf4j
@Component
@Order(16)
public class EquipTimeSeriesSchema implements ApplicationRunner {

    /**
     * 表名、分区时间列、压缩分段列。
     */
    private static final List<SeriesTable> TABLES = List.of(
            new SeriesTable("t_equip_state_snapshot", "time", "sn"),
            new SeriesTable("t_equip_collect", "time", "sn"),
            new SeriesTable("t_workshop_collect", "time", "workshop_id"),
            new SeriesTable("t_equip_record_online", "start_time", "sn"),
            new SeriesTable("t_equip_record_run", "start_time", "sn"),
            new SeriesTable("t_equip_record_alarm", "start_time", "sn")
    );

    private static final DateTimeFormatter SQL_TS = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Autowired
    private EquipOnlineBucketCountJob equipOnlineBucketCountJob;

    @Override
    public void run(ApplicationArguments args) {
        try {
            jdbcTemplate.execute("CREATE EXTENSION IF NOT EXISTS timescaledb");
            prepareWorkshopCollect();
            for (SeriesTable table : TABLES) {
                ensureHypertable(table);
                jdbcTemplate.execute("""
                        CREATE INDEX IF NOT EXISTS %s
                        ON %s (%s, %s DESC)
                        """.formatted(seriesIndexName(table), table.name(), table.segmentBy(), table.timeColumn()));
                ensureCompression(table);
            }
            jdbcTemplate.execute("""
                    CREATE INDEX IF NOT EXISTS idx_t_equip_state_snapshot_online_time_sn
                    ON t_equip_state_snapshot (time, sn)
                    WHERE online_state = 1
                    """);
            jdbcTemplate.execute("""
                    CREATE INDEX IF NOT EXISTS idx_t_equip_record_online_sn_event
                    ON t_equip_record_online (sn, event_id)
                    """);
            jdbcTemplate.execute("""
                    CREATE INDEX IF NOT EXISTS idx_t_equip_record_run_sn_event
                    ON t_equip_record_run (sn, event_id)
                    """);
            jdbcTemplate.execute("""
                    CREATE INDEX IF NOT EXISTS idx_t_equip_record_alarm_sn_event
                    ON t_equip_record_alarm (sn, event_id)
                    """);
            ensureOnlineBucketIndexes();
            ensureOnlineBucketCountTable();
            ensureStateDayAggregate();
            log.info("设备时序表已使用 Timescale hypertable: {}",
                    TABLES.stream().map(SeriesTable::name).toList());
            startTrendRefresh();
        } catch (RuntimeException ex) {
            log.error("设备时序表未转成 hypertable。数据库镜像需要 timescale/timescaledb-ha，且 shared_preload_libraries 包含 timescaledb", ex);
        }
    }

    /**
     * 今日在线汇总走短区间的 (start_time) 索引，未结束区间走部分索引，超过 10 分钟的已结束区间单独走 end_time 索引。
     */
    private void ensureOnlineBucketIndexes() {
        jdbcTemplate.execute("""
                CREATE INDEX IF NOT EXISTS idx_t_equip_record_online_state1_span
                ON t_equip_record_online (start_time, end_time, sn)
                WHERE state = 1
                """);
        jdbcTemplate.execute("""
                CREATE INDEX IF NOT EXISTS idx_t_equip_record_online_open_state1
                ON t_equip_record_online (start_time, sn)
                WHERE state = 1 AND end_time IS NULL
                """);
        jdbcTemplate.execute("""
                CREATE INDEX IF NOT EXISTS idx_t_equip_record_online_long_state1
                ON t_equip_record_online (end_time, start_time, sn)
                WHERE state = 1 AND end_time IS NOT NULL AND end_time > start_time + interval '10 minutes'
                """);
    }

    private void ensureOnlineBucketCountTable() {
        jdbcTemplate.execute("""
                CREATE TABLE IF NOT EXISTS t_equip_online_10min_count (
                    bucket timestamp(6) NOT NULL,
                    workshop_code varchar(50) NOT NULL DEFAULT '',
                    num integer NOT NULL,
                    PRIMARY KEY (bucket, workshop_code)
                )
                """);
        jdbcTemplate.execute("""
                COMMENT ON TABLE t_equip_online_10min_count IS '首页今日在线：每 10 分钟、每个场景的在线设备数'
                """);
    }

    /**
     * 近 7 日趋势读这张连续聚合：每台设备每天一行。查询不再扫描 30 秒快照。
     */
    private void ensureStateDayAggregate() {
        jdbcTemplate.execute("""
                CREATE MATERIALIZED VIEW IF NOT EXISTS cagg_equip_state_day
                WITH (timescaledb.continuous) AS
                SELECT
                    time_bucket(INTERVAL '1 day', time) AS bucket,
                    sn,
                    max(online_state) AS online_state,
                    bool_or(online_state = 0) AS online_off,
                    max(run_state) AS run_state,
                    bool_or(run_state = 0) AS run_off,
                    max(alarm_state) AS alarm_state,
                    bool_or(alarm_state = 0) AS alarm_off
                FROM t_equip_state_snapshot
                GROUP BY time_bucket(INTERVAL '1 day', time), sn
                WITH NO DATA
                """);
        jdbcTemplate.execute("""
                ALTER MATERIALIZED VIEW cagg_equip_state_day SET (timescaledb.materialized_only = true)
                """);
        jdbcTemplate.queryForList("""
                SELECT add_continuous_aggregate_policy('cagg_equip_state_day',
                    start_offset => INTERVAL '8 days',
                    end_offset => INTERVAL '1 minute',
                    schedule_interval => INTERVAL '1 minute',
                    if_not_exists => TRUE)
                """);
    }

    private void startTrendRefresh() {
        Thread thread = new Thread(this::refreshTrendAggregates, "equip-trend-aggregate");
        thread.setDaemon(true);
        thread.start();
    }

    private void refreshTrendAggregates() {
        try {
            equipOnlineBucketCountJob.refreshRecent();
        } catch (RuntimeException ex) {
            log.error("今日在线汇总初始化失败", ex);
        }
        refreshStateDayIfMissing();
    }

    /**
     * 已经有汇总的历史日不再重刷。今天和还没汇总的日期按天补齐，新的一天先出来。
     */
    private void refreshStateDayIfMissing() {
        LocalDate today = LocalDate.now(ZoneId.of("GMT+8"));
        for (int age = 0; age <= 8; age++) {
            LocalDate day = today.minusDays(age);
            if (age > 0 && stateDayExists(day)) {
                continue;
            }
            LocalDate next = day.plusDays(1);
            long began = System.currentTimeMillis();
            try {
                jdbcTemplate.execute("""
                        CALL refresh_continuous_aggregate('cagg_equip_state_day',
                            TIMESTAMP '%s', TIMESTAMP '%s')
                        """.formatted(SQL_TS.format(day.atStartOfDay()), SQL_TS.format(next.atStartOfDay())));
                log.info("设备状态按天汇总 {} 已刷新，耗时 {} ms", day, System.currentTimeMillis() - began);
            } catch (RuntimeException ex) {
                log.error("设备状态按天汇总 {} 刷新失败", day, ex);
            }
        }
    }

    private boolean stateDayExists(LocalDate day) {
        List<Integer> rows = jdbcTemplate.query(
                "SELECT 1 FROM cagg_equip_state_day WHERE bucket = ? LIMIT 1",
                (rs, rowNum) -> 1,
                Timestamp.valueOf(day.atStartOfDay()));
        return !rows.isEmpty();
    }

    /**
     * 场景采集原先以 id 做主键，且 time 可空。hypertable 的唯一约束必须包含分区列。
     */
    private void prepareWorkshopCollect() {
        if (isHypertable("t_workshop_collect")) {
            return;
        }
        jdbcTemplate.execute("ALTER TABLE t_workshop_collect DROP CONSTRAINT IF EXISTS t_workshop_collect_pkey");
        jdbcTemplate.update("""
                UPDATE t_workshop_collect
                SET time = COALESCE(created_time, CURRENT_TIMESTAMP)
                WHERE time IS NULL
                """);
        jdbcTemplate.execute("ALTER TABLE t_workshop_collect ALTER COLUMN time SET NOT NULL");
    }

    private void ensureHypertable(SeriesTable table) {
        if (isHypertable(table.name())) {
            return;
        }
        jdbcTemplate.queryForList("""
                SELECT * FROM create_hypertable('%s'::regclass, '%s',
                    chunk_time_interval => INTERVAL '1 day',
                    migrate_data => TRUE)
                """.formatted("public." + table.name(), table.timeColumn()));
    }

    private boolean isHypertable(String table) {
        Integer existing = jdbcTemplate.queryForObject("""
                SELECT count(*) FROM timescaledb_information.hypertables
                WHERE hypertable_schema = 'public' AND hypertable_name = ?
                """, Integer.class, table);
        return existing != null && existing > 0;
    }

    private void ensureCompression(SeriesTable table) {
        Boolean enabled = jdbcTemplate.queryForObject("""
                SELECT compression_enabled FROM timescaledb_information.hypertables
                WHERE hypertable_schema = 'public' AND hypertable_name = ?
                """, Boolean.class, table.name());
        if (!Boolean.TRUE.equals(enabled)) {
            jdbcTemplate.execute("""
                    ALTER TABLE %s SET (
                        timescaledb.compress,
                        timescaledb.compress_segmentby = '%s',
                        timescaledb.compress_orderby = '%s DESC'
                    )
                    """.formatted(table.name(), table.segmentBy(), table.timeColumn()));
        }
        jdbcTemplate.queryForList("""
                SELECT add_compression_policy('%s'::regclass, INTERVAL '7 days', if_not_exists => TRUE)
                """.formatted("public." + table.name()));
    }

    private static String seriesIndexName(SeriesTable table) {
        String segment = "workshop_id".equals(table.segmentBy()) ? "workshop" : table.segmentBy();
        String time = "time".equals(table.timeColumn()) ? "time" : "start";
        return "idx_" + table.name() + "_" + segment + "_" + time;
    }

    private record SeriesTable(String name, String timeColumn, String segmentBy) {
    }
}
