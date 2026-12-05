package com.ourexists.omes.portal.device.ts;

import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.annotation.Order;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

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

    @Autowired
    private JdbcTemplate jdbcTemplate;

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
            log.info("设备时序表已使用 Timescale hypertable: {}",
                    TABLES.stream().map(SeriesTable::name).toList());
        } catch (RuntimeException ex) {
            log.error("设备时序表未转成 hypertable。数据库镜像需要 timescale/timescaledb-ha，且 shared_preload_libraries 包含 timescaledb", ex);
        }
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
