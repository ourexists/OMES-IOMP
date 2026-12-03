/*
 * Copyright (c) 2025. created by ourexists.https://gitee.com/ourexists
 */

package com.ourexists.omes.device.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.ourexists.omes.device.pojo.EquipHealthIndicator;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.Date;
import java.util.List;
import java.util.Map;

@Mapper
public interface EquipHealthIndicatorMapper extends BaseMapper<EquipHealthIndicator> {

    List<Map<String, Object>> summarizeByLevel(@Param("tenantId") String tenantId,
                                                @Param("start") Date start,
                                                @Param("end") Date end,
                                                @Param("workshopCodes") List<String> workshopCodes);
}
