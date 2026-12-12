/*
 * Copyright (c) 2025. created by ourexists.https://gitee.com/ourexists
 */

package com.ourexists.omes.device.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.ourexists.omes.device.model.EquipStateSnapshotCountDto;
import com.ourexists.omes.device.model.EquipStateSnapshotCountQuery;
import com.ourexists.omes.device.pojo.EquipRecordEventEndPatch;
import com.ourexists.omes.device.pojo.EquipRecordOnline;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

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
     * 按 10 分钟统计该时段处于在线的设备数。在线区间与桶重叠即计入，同一设备只计一次。
     * 没有设备在线的桶为 0，不补当前时间之后。
     */
    @Select("<script>" +
            "<choose>" +
            "<when test='startDate!=null and endDate!=null'>" +
            "SELECT COUNT(DISTINCT a.sn) AS num, d.bucket AS time " +
            "FROM generate_series(" +
            "time_bucket('10 minutes', CAST(#{startDate} AS timestamp)), " +
            "time_bucket('10 minutes', LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP)), " +
            "interval '10 minutes') AS d(bucket) " +
            "LEFT JOIN (" +
            "SELECT a.sn, a.start_time, a.end_time " +
            "FROM t_equip_record_online a " +
            "WHERE a.state = 1 " +
            "AND a.start_time &lt; LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP) + interval '10 minutes' " +
            "AND (a.end_time IS NULL OR a.end_time &gt; CAST(#{startDate} AS timestamp)) " +
            "<if test='workshopCodes!=null and workshopCodes.size>0'>" +
            "AND a.sn IN (SELECT self_code FROM t_equip WHERE workshop_code IN " +
            "<foreach collection='workshopCodes' item='code' open='(' close=')' separator=','>" +
            "#{code}" +
            "</foreach>) " +
            "</if>" +
            ") a ON a.start_time &lt; d.bucket + interval '10 minutes' " +
            "AND (a.end_time IS NULL OR a.end_time &gt; d.bucket) " +
            "GROUP BY d.bucket " +
            "ORDER BY d.bucket" +
            "</when>" +
            "<otherwise>" +
            "SELECT CAST(0 AS bigint) AS num, LOCALTIMESTAMP AS time WHERE 1 = 0" +
            "</otherwise>" +
            "</choose>" +
            "</script>")
    List<EquipStateSnapshotCountDto> countOnlineNumByTime(EquipStateSnapshotCountQuery dto);
}
