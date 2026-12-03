/*
 * Copyright (c) 2025. created by ourexists.https://gitee.com/ourexists
 */

package com.ourexists.omes.device.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.ourexists.era.framework.core.utils.DateUtil;
import com.ourexists.era.framework.orm.mybatisplus.service.AbstractMyBatisPlusService;
import com.ourexists.omes.device.mapper.EquipHealthIndicatorMapper;
import com.ourexists.omes.device.model.EquipHealthIndicatorDto;
import com.ourexists.omes.device.model.EquipHealthIndicatorPageQuery;
import com.ourexists.omes.device.model.EquipHealthSummaryDto;
import com.ourexists.omes.device.pojo.EquipHealthIndicator;
import com.ourexists.omes.device.service.EquipHealthIndicatorService;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.Date;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

@Service
public class EquipHealthIndicatorServiceImpl extends AbstractMyBatisPlusService<EquipHealthIndicatorMapper, EquipHealthIndicator>
        implements EquipHealthIndicatorService {

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void saveOrUpdate(EquipHealthIndicatorDto dto) {
        this.saveOrUpdate(EquipHealthIndicator.fromDto(dto));
    }

    @Override
    public EquipHealthIndicatorDto getLatestBySn(String sn, Date statTime) {
        EquipHealthIndicator one = this.getOne(
                new LambdaQueryWrapper<EquipHealthIndicator>()
                        .eq(EquipHealthIndicator::getSn, sn)
                        .eq(EquipHealthIndicator::getStatTime, statTime));
        return one != null ? EquipHealthIndicator.toDto(one) : null;
    }

    @Override
    public EquipHealthIndicatorDto getLatestBySn(String sn) {
        EquipHealthIndicator one = this.getOne(new LambdaQueryWrapper<EquipHealthIndicator>()
                .eq(EquipHealthIndicator::getSn, sn)
                .orderByDesc(EquipHealthIndicator::getStatTime));
        return one != null ? EquipHealthIndicator.toDto(one) : null;
    }

    @Override
    public List<EquipHealthIndicatorDto> listByStatTime(EquipHealthIndicatorPageQuery pageQuery) {
        LambdaQueryWrapper<EquipHealthIndicator> qw = new LambdaQueryWrapper<EquipHealthIndicator>()
                .between(pageQuery.getStatTime() != null,
                        EquipHealthIndicator::getStatTime,
                        DateUtil.getDayStart(pageQuery.getStatTime()),
                        DateUtil.getDayEnd(pageQuery.getStatTime()));
        return this.list(qw).stream()
                .map(EquipHealthIndicator::toDto)
                .collect(Collectors.toList());
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void saveBatch(List<EquipHealthIndicatorDto> list) {
        for (EquipHealthIndicatorDto dto : list) {
            saveOrUpdate(dto);
        }
    }

    @Override
    public EquipHealthSummaryDto summarize(Date statTime, String tenantId, List<String> workshopCodes) {
        EquipHealthSummaryDto summary = new EquipHealthSummaryDto();
        if (workshopCodes != null && workshopCodes.isEmpty()) {
            return summary;
        }
        Date day = statTime == null ? new Date() : statTime;
        List<Map<String, Object>> rows = this.baseMapper.summarizeByLevel(
                tenantId,
                DateUtil.getDayStart(day),
                DateUtil.getDayEnd(day),
                workshopCodes);
        long scoreSum = 0;
        long total = 0;
        for (Map<String, Object> row : rows) {
            int level = intValue(first(row, "health_level", "healthLevel"));
            long cnt = longValue(first(row, "cnt", "CNT"));
            scoreSum += longValue(first(row, "score_sum", "scoreSum"));
            total += cnt;
            if (level <= 0) {
                summary.setHealthy(summary.getHealthy() + (int) cnt);
            } else if (level == 1) {
                summary.setAttention(summary.getAttention() + (int) cnt);
            } else if (level == 2) {
                summary.setWarning(summary.getWarning() + (int) cnt);
            } else {
                summary.setFault(summary.getFault() + (int) cnt);
            }
        }
        if (total > 0) {
            summary.setAvgScore((int) Math.round(scoreSum / (double) total));
        }
        return summary;
    }

    private static Object first(Map<String, Object> row, String... keys) {
        if (row == null) {
            return null;
        }
        for (String key : keys) {
            if (row.containsKey(key) && row.get(key) != null) {
                return row.get(key);
            }
        }
        return null;
    }

    private static int intValue(Object value) {
        if (value instanceof Number number) {
            return number.intValue();
        }
        if (value == null) {
            return 0;
        }
        try {
            return Integer.parseInt(String.valueOf(value));
        } catch (NumberFormatException ex) {
            return 0;
        }
    }

    private static long longValue(Object value) {
        if (value instanceof Number number) {
            return number.longValue();
        }
        if (value == null) {
            return 0;
        }
        try {
            return Long.parseLong(String.valueOf(value));
        } catch (NumberFormatException ex) {
            return 0;
        }
    }
}
