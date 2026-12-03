/*
 * Copyright (c) 2025. created by ourexists.https://gitee.com/ourexists
 */

package com.ourexists.omes.device.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.ourexists.era.framework.orm.mybatisplus.service.AbstractMyBatisPlusService;
import com.ourexists.omes.device.mapper.EquipMapper;
import com.ourexists.omes.device.model.EquipPageQuery;
import com.ourexists.omes.device.model.EquipRealtimeScopeQuery;
import com.ourexists.omes.device.model.WorkshopEquipCount;
import com.ourexists.omes.device.pojo.Equip;
import com.ourexists.omes.device.pojo.GwBinding;
import com.ourexists.omes.device.pojo.Workshop;
import com.ourexists.omes.device.service.EquipService;
import com.ourexists.omes.device.service.GwBindingService;
import com.ourexists.omes.device.service.WorkshopService;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.util.CollectionUtils;
import org.springframework.util.StringUtils;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

@Service
public class EquipServiceImpl extends AbstractMyBatisPlusService<EquipMapper, Equip> implements EquipService {

    @Autowired
    private WorkshopService workshopService;
    @Autowired
    private GwBindingService gwBindingService;

    @Override
    public Page<Equip> selectByPage(EquipPageQuery dto) {
        applyWorkshopCascade(dto);
        LambdaQueryWrapper<Equip> qw = new LambdaQueryWrapper<Equip>()
                .eq(StringUtils.hasText(dto.getWorkshopCode()), Equip::getWorkshopCode, dto.getWorkshopCode())
                .eq(StringUtils.hasText(dto.getSelfCode()), Equip::getSelfCode, dto.getSelfCode())
                .eq(StringUtils.hasText(dto.getType()), Equip::getType, dto.getType())
                .in(!CollectionUtils.isEmpty(dto.getWorkshopCodes()), Equip::getWorkshopCode, dto.getWorkshopCodes())
                .like(StringUtils.hasText(dto.getName()), Equip::getName, dto.getName())
                .isNotNull(dto.getExistHealth() != null && dto.getExistHealth(), Equip::getHealthTemplateId)
                .orderByDesc(Equip::getId);
        if (StringUtils.hasText(dto.getGwId())) {
            List<String> equipIds = gwBindingService.list(new LambdaQueryWrapper<GwBinding>()
                            .eq(GwBinding::getGwId, dto.getGwId())
                            .select(GwBinding::getEquipId)).stream()
                    .map(GwBinding::getEquipId)
                    .toList();
            if (CollectionUtils.isEmpty(equipIds)) {
                return new Page<>(dto.getPage(), dto.getPageSize(), 0);
            }
            qw.in(Equip::getId, equipIds);
        }
        return this.page(new Page<>(dto.getPage(), dto.getPageSize()), qw);
    }

    @Override
    public Equip getBySelfCode(String selfCode) {
        if (selfCode == null || selfCode.isEmpty()) return null;
        return getOne(new LambdaQueryWrapper<Equip>().eq(Equip::getSelfCode, selfCode).last("limit 1"));
    }

    @Override
    public List<Equip> listByHealthTemplateId(String healthTemplateId) {
        if (healthTemplateId == null || healthTemplateId.isEmpty()) return new ArrayList<>();
        return list(new LambdaQueryWrapper<Equip>().eq(Equip::getHealthTemplateId, healthTemplateId));
    }

    @Override
    public List<Equip> listByModelIds(List<String> modelIds) {
        if (CollectionUtils.isEmpty(modelIds)) {
            return new ArrayList<>();
        }
        return list(new LambdaQueryWrapper<Equip>().in(Equip::getModelId, modelIds));
    }

    @Override
    public List<Equip> listByProductCodes(List<String> productCodes) {
        if (CollectionUtils.isEmpty(productCodes)) {
            return new ArrayList<>();
        }
        return list(new LambdaQueryWrapper<Equip>().in(Equip::getType, productCodes));
    }

    @Override
    public long countRealtimeScope(EquipRealtimeScopeQuery query) {
        if (scopeMiss(query)) {
            return 0;
        }
        return count(scopeWrapper(query, false));
    }

    @Override
    public Page<Equip> pageRealtimeScope(EquipRealtimeScopeQuery query, int page, int pageSize, boolean searchCount) {
        if (scopeMiss(query)) {
            return new Page<>(page, pageSize, 0);
        }
        Page<Equip> mpPage = new Page<>(page, pageSize);
        mpPage.setSearchCount(searchCount);
        return page(mpPage, scopeWrapper(query, true));
    }

    @Override
    public List<String> listRealtimeSelfCodes(EquipRealtimeScopeQuery query, int limit) {
        if (scopeMiss(query) || limit <= 0) {
            return new ArrayList<>();
        }
        LambdaQueryWrapper<Equip> wrapper = scopeWrapper(query, false);
        wrapper.select(Equip::getSelfCode);
        wrapper.last("limit " + limit);
        List<Equip> rows = list(wrapper);
        List<String> codes = new ArrayList<>(rows.size());
        for (Equip row : rows) {
            if (row != null && StringUtils.hasText(row.getSelfCode())) {
                codes.add(row.getSelfCode());
            }
        }
        return codes;
    }

    @Override
    public List<Equip> scanRealtimeScope(EquipRealtimeScopeQuery query, String idCursor, int limit) {
        if (scopeMiss(query) || limit <= 0) {
            return new ArrayList<>();
        }
        LambdaQueryWrapper<Equip> wrapper = scopeWrapper(query, true);
        wrapper.lt(StringUtils.hasText(idCursor), Equip::getId, idCursor);
        wrapper.last("limit " + limit);
        return list(wrapper);
    }

    @Override
    public List<WorkshopEquipCount> listWorkshopCounts(EquipPageQuery dto) {
        if (dto == null) {
            return new ArrayList<>();
        }
        applyWorkshopCascade(dto);
        if (dto.getWorkshopCodes() != null && dto.getWorkshopCodes().isEmpty()) {
            return new ArrayList<>();
        }
        QueryWrapper<Equip> qw = new QueryWrapper<>();
        qw.select("workshop_code", "count(*) as cnt");
        qw.eq(StringUtils.hasText(dto.getWorkshopCode()), "workshop_code", dto.getWorkshopCode());
        qw.eq(StringUtils.hasText(dto.getSelfCode()), "self_code", dto.getSelfCode());
        qw.eq(StringUtils.hasText(dto.getType()), "type", dto.getType());
        qw.in(!CollectionUtils.isEmpty(dto.getWorkshopCodes()), "workshop_code", dto.getWorkshopCodes());
        qw.like(StringUtils.hasText(dto.getName()), "name", dto.getName());
        qw.isNotNull("workshop_code");
        qw.groupBy("workshop_code");
        List<Map<String, Object>> rows = listMaps(qw);
        List<WorkshopEquipCount> counts = new ArrayList<>(rows.size());
        for (Map<String, Object> row : rows) {
            if (row == null) {
                continue;
            }
            Object code = firstPresent(row, "workshop_code", "workshopCode", "WORKSHOP_CODE");
            if (code == null || !StringUtils.hasText(String.valueOf(code))) {
                continue;
            }
            WorkshopEquipCount item = new WorkshopEquipCount();
            item.setWorkshopCode(String.valueOf(code));
            item.setTotal(longValue(firstPresent(row, "cnt", "CNT")));
            counts.add(item);
        }
        return counts;
    }

    private void applyWorkshopCascade(EquipPageQuery dto) {
        if (dto.getNeedWorkshopCascade() == null || !dto.getNeedWorkshopCascade() || !StringUtils.hasText(dto.getWorkshopCode())) {
            return;
        }
        List<String> workShopCodes = new ArrayList<>();
        workShopCodes.add(dto.getWorkshopCode());
        List<Workshop> children = workshopService.queryChildBySelfCode(dto.getWorkshopCode());
        workShopCodes.addAll(children.stream().map(Workshop::getSelfCode).toList());
        dto.setWorkshopCode(null);
        if (!CollectionUtils.isEmpty(dto.getWorkshopCodes())) {
            List<String> ty = dto.getWorkshopCodes();
            List<String> intersection = ty.stream()
                    .filter(workShopCodes::contains)
                    .collect(Collectors.toList());
            dto.setWorkshopCodes(intersection);
        } else {
            dto.setWorkshopCodes(workShopCodes);
        }
    }

    private static Object firstPresent(Map<String, Object> row, String... keys) {
        for (String key : keys) {
            if (row.containsKey(key) && row.get(key) != null) {
                return row.get(key);
            }
        }
        return null;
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

    private boolean scopeMiss(EquipRealtimeScopeQuery query) {
        if (query == null) {
            return true;
        }
        if (query.getWorkshopCodes() != null && query.getWorkshopCodes().isEmpty()) {
            return true;
        }
        return query.getSelfCodes() != null && query.getSelfCodes().isEmpty();
    }

    private LambdaQueryWrapper<Equip> scopeWrapper(EquipRealtimeScopeQuery query, boolean orderById) {
        LambdaQueryWrapper<Equip> wrapper = new LambdaQueryWrapper<Equip>()
                .eq(StringUtils.hasText(query.getSelfCode()), Equip::getSelfCode, query.getSelfCode())
                .eq(StringUtils.hasText(query.getType()), Equip::getType, query.getType())
                .like(StringUtils.hasText(query.getName()), Equip::getName, query.getName())
                .in(!CollectionUtils.isEmpty(query.getWorkshopCodes()), Equip::getWorkshopCode, query.getWorkshopCodes())
                .in(!CollectionUtils.isEmpty(query.getSelfCodes()), Equip::getSelfCode, query.getSelfCodes());
        if (orderById) {
            // count() 会把 select 列写进 COUNT(...)，PostgreSQL 没有多参数 count
            wrapper.select(Equip::getId, Equip::getName, Equip::getSelfCode, Equip::getType, Equip::getWorkshopCode);
            wrapper.orderByDesc(Equip::getId);
        }
        return wrapper;
    }
}
