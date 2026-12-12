/*
 * Copyright (c) 2025. created by ourexists.https://gitee.com/ourexists
 */

package com.ourexists.omes.device.service;

import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.ourexists.era.framework.orm.mybatisplus.service.IMyBatisPlusService;
import com.ourexists.omes.device.core.equip.cache.EquipRealtime;
import com.ourexists.omes.device.model.EquipRecordCountQuery;
import com.ourexists.omes.device.model.EquipRecordOnlineDto;
import com.ourexists.omes.device.model.EquipRecordOnlinePageQuery;
import com.ourexists.omes.device.model.EquipRecordOnlineVo;
import com.ourexists.omes.device.model.EquipStateSnapshotCountDto;
import com.ourexists.omes.device.model.EquipStateSnapshotCountQuery;
import com.ourexists.omes.device.pojo.EquipRecordOnline;

import java.util.Date;
import java.util.List;

/**
 * @author pengcheng
 * @date 2022/4/2 16:19
 * @since 1.0.0
 */
public interface EquipRecordOnlineService extends IMyBatisPlusService<EquipRecordOnline> {

    Page<EquipRecordOnline> selectByPage(EquipRecordOnlinePageQuery dto);

    void delete(List<String> ids);

    void add(EquipRecordOnlineDto dto);

    void addBatch(List<EquipRecordOnlineDto> dtos);

    List<EquipRecordOnlineVo> countMerging(EquipRealtime equipRealtime, EquipRecordCountQuery query);

    List<EquipStateSnapshotCountDto> countOnlineNumByTime(EquipStateSnapshotCountQuery query);

    /**
     * 重算 [startDate, endDate] 内每 10 分钟的在线设备数，写入 t_equip_online_10min_count。
     */
    void rebuildOnlineBucketCount(Date startDate, Date endDate);
}
