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
     * 按天统计。time_bucket 走 hypertable 分块；缺的天数补 0。
     * 统计的是当天出现过该状态的设备数，不再按最大时间回表自连接。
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
            "SELECT time_bucket('1 day', a.time) AS bucket, COUNT(DISTINCT a.sn) AS num " +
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
            "SELECT COUNT(DISTINCT a.sn) AS num, time_bucket('1 day', a.time) AS time " +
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
    List<EquipStateSnapshotCountDto> countNumByTimeDay(EquipStateSnapshotCountQuery dto);
}
