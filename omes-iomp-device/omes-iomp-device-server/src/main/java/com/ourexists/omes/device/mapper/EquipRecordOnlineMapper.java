/*
 * Copyright (c) 2025. created by ourexists.https://gitee.com/ourexists
 */

package com.ourexists.omes.device.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.ourexists.omes.device.model.EquipStateSnapshotCountDto;
import com.ourexists.omes.device.model.EquipStateSnapshotCountQuery;
import com.ourexists.omes.device.pojo.EquipRecordEventEndPatch;
import com.ourexists.omes.device.pojo.EquipRecordOnline;
import org.apache.ibatis.annotations.Delete;
import org.apache.ibatis.annotations.Insert;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

import java.util.Date;
import java.util.List;

/**
 * @author pengcheng
 * @date 2022/4/2 16:19
 * @since 1.0.0
 */
@Mapper
public interface EquipRecordOnlineMapper extends BaseMapper<EquipRecordOnline> {

    @Update({
            "<script>",
            "UPDATE t_equip_record_online a SET end_time = v.end_time FROM (",
            "<foreach collection='items' item='it' separator=' UNION ALL '>",
            "SELECT #{it.sn} AS sn, #{it.eventId} AS event_id, CAST(#{it.endTime} AS TIMESTAMP) AS end_time",
            "</foreach>",
            ") v WHERE a.sn = v.sn AND a.event_id = v.event_id",
            "</script>"
    })
    int batchUpdateEndTimeByEventId(@Param("items") List<EquipRecordEventEndPatch> items);

    /**
     * 按 10 分钟读取已汇总的在线设备数。汇总表由后台按在线区间重算，页面不再扫描原始区间。
     * 未选场景时读 workshop_code = __all__ 的合计。没有设备在线的桶为 0，不补当前时间之后。
     */
    @Select("<script>" +
            "<choose>" +
            "<when test='startDate!=null and endDate!=null'>" +
            "SELECT COALESCE(SUM(c.num), 0)::int AS num, d.bucket AS time " +
            "FROM generate_series(" +
            "time_bucket('10 minutes', CAST(#{startDate} AS timestamp)), " +
            "time_bucket('10 minutes', LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP)), " +
            "interval '10 minutes') AS d(bucket) " +
            "LEFT JOIN t_equip_online_10min_count c ON c.bucket = d.bucket " +
            "AND c.bucket &gt;= time_bucket('10 minutes', CAST(#{startDate} AS timestamp)) " +
            "AND c.bucket &lt;= time_bucket('10 minutes', LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP)) " +
            "<choose>" +
            "<when test='workshopCodes!=null and workshopCodes.size>0'>" +
            "AND c.workshop_code IN " +
            "<foreach collection='workshopCodes' item='code' open='(' close=')' separator=','>" +
            "#{code}" +
            "</foreach> " +
            "</when>" +
            "<otherwise>" +
            "AND c.workshop_code = '__all__' " +
            "</otherwise>" +
            "</choose>" +
            "GROUP BY d.bucket " +
            "ORDER BY d.bucket" +
            "</when>" +
            "<otherwise>" +
            "SELECT CAST(0 AS int) AS num, LOCALTIMESTAMP AS time WHERE 1 = 0" +
            "</otherwise>" +
            "</choose>" +
            "</script>")
    List<EquipStateSnapshotCountDto> countOnlineNumByTime(EquipStateSnapshotCountQuery dto);

    @Select("SELECT set_config('work_mem', '128MB', true)")
    String localWorkMemForOnlineBucket();

    @Select("SELECT set_config('jit', 'off', true)")
    String localJitOffForOnlineBucket();

    @Select("SELECT set_config('plan_cache_mode', 'force_custom_plan', true)")
    String localCustomPlanForOnlineBucket();

    @Delete("DELETE FROM t_equip_online_10min_count " +
            "WHERE bucket >= time_bucket('10 minutes', CAST(#{startDate} AS timestamp)) " +
            "AND bucket <= time_bucket('10 minutes', LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP))")
    int deleteOnlineBucketCount(@Param("startDate") Date startDate, @Param("endDate") Date endDate);

    /**
     * 短在线区间只落到开始桶和跨过的下一桶；长区间和未结束区间按 10 分钟展开。
     * 时间条件直接写在分区列上，让 Timescale 丢掉无关分块。
     * 同一设备在同一桶只计一次，再按当前所属场景拆开，供首页筛选。
     */
    @Insert("WITH segs AS MATERIALIZED (" +
            "SELECT a.sn, a.start_time, a.end_time " +
            "FROM t_equip_record_online a " +
            "WHERE a.state = 1 " +
            "AND a.end_time IS NOT NULL " +
            "AND a.end_time <= a.start_time + interval '10 minutes' " +
            "AND a.start_time >= CAST(#{startDate} AS timestamp) - interval '10 minutes' " +
            "AND a.start_time < LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP) " +
            "AND a.end_time > CAST(#{startDate} AS timestamp)" +
            "), spans AS MATERIALIZED (" +
            "SELECT a.sn, a.start_time, a.end_time " +
            "FROM t_equip_record_online a " +
            "WHERE a.state = 1 AND a.end_time IS NULL " +
            "AND a.start_time < LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP) " +
            "UNION ALL " +
            "SELECT a.sn, a.start_time, a.end_time " +
            "FROM t_equip_record_online a " +
            "WHERE a.state = 1 AND a.end_time IS NOT NULL " +
            "AND a.end_time > a.start_time + interval '10 minutes' " +
            "AND a.end_time > CAST(#{startDate} AS timestamp) " +
            "AND a.start_time < LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP)" +
            "), hits AS (" +
            "SELECT sn, time_bucket('10 minutes', start_time) AS bucket FROM segs " +
            "UNION ALL " +
            "SELECT sn, time_bucket('10 minutes', start_time) + interval '10 minutes' " +
            "FROM segs " +
            "WHERE end_time > time_bucket('10 minutes', start_time) + interval '10 minutes' " +
            "UNION ALL " +
            "SELECT s.sn, gs AS bucket " +
            "FROM spans s " +
            "CROSS JOIN LATERAL generate_series(" +
            "time_bucket('10 minutes', GREATEST(s.start_time, CAST(#{startDate} AS timestamp))), " +
            "time_bucket('10 minutes', CASE WHEN s.end_time IS NULL THEN LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP) " +
            "ELSE LEAST(s.end_time - interval '1 millisecond', LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP)) END), " +
            "interval '10 minutes') gs" +
            "), grouped AS MATERIALIZED (" +
            "SELECT h.bucket AS bucket, COALESCE(e.workshop_code, '') AS workshop_code, COUNT(DISTINCT h.sn)::int AS num " +
            "FROM hits h " +
            "LEFT JOIN (SELECT DISTINCT ON (self_code) self_code, workshop_code FROM t_equip ORDER BY self_code) e " +
            "ON e.self_code = h.sn " +
            "WHERE h.bucket >= time_bucket('10 minutes', CAST(#{startDate} AS timestamp)) " +
            "AND h.bucket <= time_bucket('10 minutes', LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP)) " +
            "GROUP BY h.bucket, COALESCE(e.workshop_code, '')" +
            ") " +
            "INSERT INTO t_equip_online_10min_count (bucket, workshop_code, num) " +
            "SELECT bucket, workshop_code, num FROM grouped " +
            "UNION ALL " +
            "SELECT bucket, '__all__', SUM(num)::int FROM grouped GROUP BY bucket")
    int insertOnlineBucketCount(@Param("startDate") Date startDate, @Param("endDate") Date endDate);
}
