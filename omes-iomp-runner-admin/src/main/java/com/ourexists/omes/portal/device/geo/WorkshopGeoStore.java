package com.ourexists.omes.portal.device.geo;

import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.annotation.Order;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;

/**
 * 场景点存在 t_workshop.geom。已有库不会重跑 data.sql，启动时把扩展、列、索引和触发器补上。
 */
@Slf4j
@Component
@Order(15)
public class WorkshopGeoStore implements ApplicationRunner {

    static final int POINT_LIMIT = 400;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    private volatile boolean ready;

    @Override
    public void run(ApplicationArguments args) {
        try {
            jdbcTemplate.execute("CREATE EXTENSION IF NOT EXISTS timescaledb");
        } catch (RuntimeException ex) {
            log.error("TimescaleDB 扩展未创建。数据库镜像需要 timescale/timescaledb-ha，且 shared_preload_libraries 包含 timescaledb", ex);
        }
        try {
            jdbcTemplate.execute("CREATE EXTENSION IF NOT EXISTS postgis");
            jdbcTemplate.execute("ALTER TABLE t_workshop ADD COLUMN IF NOT EXISTS geom geography(Point,4326)");
            jdbcTemplate.execute("CREATE INDEX IF NOT EXISTS idx_t_workshop_geom ON t_workshop USING gist (geom)");
            jdbcTemplate.execute("""
                    CREATE OR REPLACE FUNCTION t_workshop_sync_geom() RETURNS trigger AS $$
                    BEGIN
                      IF NEW.lng IS NULL OR NEW.lat IS NULL OR (NEW.lng = 0 AND NEW.lat = 0)
                         OR abs(NEW.lng) > 180 OR abs(NEW.lat) > 90 THEN
                        NEW.geom = NULL;
                      ELSE
                        NEW.geom = ST_SetSRID(ST_MakePoint(NEW.lng::float8, NEW.lat::float8), 4326)::geography;
                      END IF;
                      RETURN NEW;
                    END;
                    $$ LANGUAGE plpgsql
                    """);
            jdbcTemplate.execute("DROP TRIGGER IF EXISTS trg_t_workshop_geom ON t_workshop");
            jdbcTemplate.execute("""
                    CREATE TRIGGER trg_t_workshop_geom
                    BEFORE INSERT OR UPDATE OF lng, lat ON t_workshop
                    FOR EACH ROW EXECUTE FUNCTION t_workshop_sync_geom()
                    """);
            jdbcTemplate.update("""
                    UPDATE t_workshop
                    SET lng = lng
                    WHERE geom IS NULL AND lng IS NOT NULL AND lat IS NOT NULL
                    """);
            ready = true;
        } catch (RuntimeException ex) {
            log.error("PostGIS 场景索引未就绪。数据库镜像需要带 PostGIS 的 timescale/timescaledb-ha", ex);
        }
    }

    public boolean ready() {
        return ready;
    }

    public int countInView(double minLng, double minLat, double maxLng, double maxLat, String codePrefix) {
        Integer count = jdbcTemplate.queryForObject("""
                SELECT count(*) FROM t_workshop
                WHERE geom IS NOT NULL
                  AND ST_Intersects(geom, ST_MakeEnvelope(?, ?, ?, ?, 4326)::geography)
                  AND (CAST(? AS varchar) IS NULL OR self_code LIKE CAST(? AS varchar))
                """, Integer.class, minLng, minLat, maxLng, maxLat, like(codePrefix), like(codePrefix));
        return count == null ? 0 : count;
    }

    public List<GeoScene> pointsInView(double minLng, double minLat, double maxLng, double maxLat, int limit, String codePrefix) {
        return jdbcTemplate.query("""
                SELECT self_code, name, ST_X(geom::geometry) AS lng, ST_Y(geom::geometry) AS lat
                FROM t_workshop
                WHERE geom IS NOT NULL
                  AND ST_Intersects(geom, ST_MakeEnvelope(?, ?, ?, ?, 4326)::geography)
                  AND (CAST(? AS varchar) IS NULL OR self_code LIKE CAST(? AS varchar))
                LIMIT ?
                """, (rs, row) -> new GeoScene(
                rs.getString("self_code"),
                rs.getString("name"),
                rs.getDouble("lng"),
                rs.getDouble("lat"),
                1,
                null), minLng, minLat, maxLng, maxLat, like(codePrefix), like(codePrefix), limit);
    }

    /** 视野里点太多时按网格聚合成少量点。total 是场景个数。 */
    public List<GeoScene> clustersInView(double minLng, double minLat, double maxLng, double maxLat, double cell, String codePrefix) {
        return jdbcTemplate.query("""
                SELECT ST_X(ST_Centroid(ST_Collect(geom::geometry))) AS lng,
                       ST_Y(ST_Centroid(ST_Collect(geom::geometry))) AS lat,
                       count(*) AS total,
                       string_agg(self_code, ',') AS codes
                FROM t_workshop
                WHERE geom IS NOT NULL
                  AND ST_Intersects(geom, ST_MakeEnvelope(?, ?, ?, ?, 4326)::geography)
                  AND (CAST(? AS varchar) IS NULL OR self_code LIKE CAST(? AS varchar))
                GROUP BY ST_SnapToGrid(geom::geometry, 0, 0, ?, ?)
                """, (rs, row) -> new GeoScene(
                null,
                null,
                rs.getDouble("lng"),
                rs.getDouble("lat"),
                rs.getInt("total"),
                rs.getString("codes")), minLng, minLat, maxLng, maxLat, like(codePrefix), like(codePrefix), cell, cell);
    }

    private static String like(String codePrefix) {
        return codePrefix == null || codePrefix.isBlank() ? null : codePrefix + "%";
    }

    public record GeoScene(String selfCode, String name, double lng, double lat, int total, String codes) {
    }

    public List<GeoScene> view(double minLng, double minLat, double maxLng, double maxLat, String codePrefix) {
        int count = countInView(minLng, minLat, maxLng, maxLat, codePrefix);
        if (count <= POINT_LIMIT) {
            return pointsInView(minLng, minLat, maxLng, maxLat, POINT_LIMIT, codePrefix);
        }
        double span = Math.max(maxLng - minLng, maxLat - minLat);
        double cell = Math.max(span / 20.0, 0.002);
        List<GeoScene> clusters = clustersInView(minLng, minLat, maxLng, maxLat, cell, codePrefix);
        if (clusters.size() <= POINT_LIMIT) {
            return clusters;
        }
        return clustersInView(minLng, minLat, maxLng, maxLat, cell * 4, codePrefix);
    }
}
