/*
 * Copyright (c) 2025. created by ourexists.https://gitee.com/ourexists
 */

package com.ourexists.omes.device.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.ourexists.omes.device.model.EquipStateSnapshotCountDto;
import com.ourexists.omes.device.model.EquipStateSnapshotCountQuery;
import com.ourexists.omes.device.pojo.EquipStateSnapshot;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Select;

import java.util.List;

/**
 * @author pengcheng
 * @date 2022/4/2 16:19
 * @since 1.0.0
 */
@Mapper
public interface EquipStateSnapshotMapper extends BaseMapper<EquipStateSnapshot> {

    /**
     * 按 10 分钟统计。按精确 time 分组时，同一秒附近的快照会在折线上叠成竖线，提示框重复列出同一系列。
     * 桶内按设备去重。缺的桶补 0，不补当前时间之后。
     */
    @Select("<script>" +
            "<choose>" +
            "<when test='startDate!=null and endDate!=null'>" +
            "SELECT COALESCE(c.num, 0) AS num, d.bucket AS time " +
            "FROM generate_series(" +
            "time_bucket('10 minutes', CAST(#{startDate} AS timestamp)), " +
            "time_bucket('10 minutes', LEAST(CAST(#{endDate} AS timestamp), LOCALTIMESTAMP)), " +
            "interval '10 minutes') AS d(bucket) " +
            "LEFT JOIN (" +
            "SELECT time_bucket('10 minutes', a.time) AS bucket, COUNT(DISTINCT a.sn) AS num " +
            "FROM t_equip_state_snapshot a " +
            "<where>" +
            "<if test='runState!=null'>" +
            "and a.run_state = #{runState} " +
            "</if>" +
            "<if test='alarmState!=null'>" +
            "and a.alarm_state = #{alarmState} " +
            "</if>" +
            "<if test='onlineState!=null'>" +
            "and a.online_state = #{onlineState} " +
            "</if>" +
            "and a.time between #{startDate} and #{endDate} " +
            "<if test='workshopCodes!=null and workshopCodes.size>0'>" +
            "and a.sn in (select self_code from t_equip where workshop_code in " +
            "<foreach collection='workshopCodes' item='code' open='(' close=')' separator=','>" +
            "#{code}" +
            "</foreach>) " +
            "</if>" +
            "</where>" +
            "GROUP BY 1" +
            ") c ON c.bucket = d.bucket " +
            "ORDER BY d.bucket" +
            "</when>" +
            "<otherwise>" +
            "SELECT COUNT(DISTINCT a.sn) AS num, time_bucket('10 minutes', a.time) AS time " +
            "FROM t_equip_state_snapshot a " +
            "<where>" +
            "<if test='runState!=null'>" +
            "and a.run_state = #{runState} " +
            "</if>" +
            "<if test='alarmState!=null'>" +
            "and a.alarm_state = #{alarmState} " +
            "</if>" +
            "<if test='onlineState!=null'>" +
            "and a.online_state = #{onlineState} " +
            "</if>" +
            "<if test='workshopCodes!=null and workshopCodes.size>0'>" +
            "and a.sn in (select self_code from t_equip where workshop_code in " +
            "<foreach collection='workshopCodes' item='code' open='(' close=')' separator=','>" +
            "#{code}" +
            "</foreach>) " +
            "</if>" +
            "</where>" +
            "GROUP BY 2 ORDER BY 2" +
            "</otherwise>" +
            "</choose>" +
            "</script>")
    List<EquipStateSnapshotCountDto> countNumByTime(EquipStateSnapshotCountQuery dto);

    /**
     * 按天统计当天出现过该状态的设备数。读连续聚合 cagg_equip_state_day（每设备每天一行），
     * 不再扫描原始快照。缺的天数补 0。
     * online/run/alarm = 1 表示当天最大值达到 1；= 0 表示当天至少有一条该状态为 0。
     */
    @Select("<script>" +
            "<choose>" +
            "<when test='startDate!=null and endDate!=null'>" +
            "SELECT COALESCE(c.num, 0) AS num, d.bucket AS time " +
            "FROM generate_series(" +
            "time_bucket('1 day', CAST(#{startDate} AS timestamp)), " +
            "time_bucket('1 day', CAST(#{endDate} AS timestamp)), " +
            "interval '1 day') AS d(bucket) " +
            "LEFT JOIN (" +
            "SELECT a.bucket AS bucket, COUNT(*)::int AS num " +
            "FROM cagg_equip_state_day a " +
            "<where>" +
            "a.bucket &gt;= time_bucket('1 day', CAST(#{startDate} AS timestamp)) " +
            "and a.bucket &lt;= time_bucket('1 day', CAST(#{endDate} AS timestamp)) " +
            "<if test='runState != null and runState == 0'>" +
            "and a.run_off " +
            "</if>" +
            "<if test='runState != null and runState != 0'>" +
            "and a.run_state = #{runState} " +
            "</if>" +
            "<if test='alarmState != null and alarmState == 0'>" +
            "and a.alarm_off " +
            "</if>" +
            "<if test='alarmState != null and alarmState != 0'>" +
            "and a.alarm_state = #{alarmState} " +
            "</if>" +
            "<if test='onlineState != null and onlineState == 0'>" +
            "and a.online_off " +
            "</if>" +
            "<if test='onlineState != null and onlineState != 0'>" +
            "and a.online_state = #{onlineState} " +
            "</if>" +
            "<if test='workshopCodes!=null and workshopCodes.size>0'>" +
            "and a.sn in (select self_code from t_equip where workshop_code in " +
            "<foreach collection='workshopCodes' item='code' open='(' close=')' separator=','>" +
            "#{code}" +
            "</foreach>) " +
            "</if>" +
            "</where>" +
            "GROUP BY a.bucket" +
            ") c ON c.bucket = d.bucket " +
            "ORDER BY d.bucket" +
            "</when>" +
            "<otherwise>" +
            "SELECT COUNT(*)::int AS num, a.bucket AS time " +
            "FROM cagg_equip_state_day a " +
            "<where>" +
            "<if test='runState != null and runState == 0'>" +
            "and a.run_off " +
            "</if>" +
            "<if test='runState != null and runState != 0'>" +
            "and a.run_state = #{runState} " +
            "</if>" +
            "<if test='alarmState != null and alarmState == 0'>" +
            "and a.alarm_off " +
            "</if>" +
            "<if test='alarmState != null and alarmState != 0'>" +
            "and a.alarm_state = #{alarmState} " +
            "</if>" +
            "<if test='onlineState != null and onlineState == 0'>" +
            "and a.online_off " +
            "</if>" +
            "<if test='onlineState != null and onlineState != 0'>" +
            "and a.online_state = #{onlineState} " +
            "</if>" +
            "<if test='workshopCodes!=null and workshopCodes.size>0'>" +
            "and a.sn in (select self_code from t_equip where workshop_code in " +
            "<foreach collection='workshopCodes' item='code' open='(' close=')' separator=','>" +
            "#{code}" +
            "</foreach>) " +
            "</if>" +
            "</where>" +
            "GROUP BY a.bucket ORDER BY a.bucket" +
            "</otherwise>" +
            "</choose>" +
            "</script>")
    List<EquipStateSnapshotCountDto> countNumByTimeDay(EquipStateSnapshotCountQuery dto);
}
