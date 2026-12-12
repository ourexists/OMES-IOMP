/*
 * Copyright (c) 2025. created by ourexists.https://gitee.com/ourexists
 */
package com.ourexists.omes.ucenter.systemconfig.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.IdWorker;
import com.ourexists.era.framework.core.exceptions.BusinessException;
import com.ourexists.era.framework.orm.mybatisplus.service.AbstractMyBatisPlusService;
import com.ourexists.omes.ucenter.systemconfig.SystemConfigDto;
import com.ourexists.omes.ucenter.systemconfig.SystemConfigKeys;
import com.ourexists.omes.ucenter.systemconfig.SystemConfigValue;
import com.ourexists.omes.ucenter.systemconfig.mapper.SystemConfigMapper;
import com.ourexists.omes.ucenter.systemconfig.pojo.SystemConfig;
import com.ourexists.omes.ucenter.systemconfig.service.SystemConfigService;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

@Service
public class SystemConfigServiceImpl
        extends AbstractMyBatisPlusService<SystemConfigMapper, SystemConfig>
        implements SystemConfigService {

    @Override
    public SystemConfigDto getAppConfig() {
        SystemConfig entity = getByKey(SystemConfigKeys.APP);
        if (entity == null) {
            SystemConfigDto dto = new SystemConfigDto();
            dto.setConfigKey(SystemConfigKeys.APP);
            dto.setConfig(new SystemConfigValue());
            return dto;
        }
        return SystemConfig.toDto(entity);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void saveAppConfig(SystemConfigDto dto) {
        SystemConfigValue value = dto.getConfig() != null ? dto.getConfig() : new SystemConfigValue();
        if (value.getBaiduMapAk() != null) {
            value.setBaiduMapAk(value.getBaiduMapAk().trim());
        }

        SystemConfig existing = getByKey(SystemConfigKeys.APP);
        if (existing == null) {
            SystemConfig entity = new SystemConfig();
            entity.setId(IdWorker.getIdStr());
            entity.setConfigKey(SystemConfigKeys.APP);
            entity.setConfig(value);
            this.save(entity);
            return;
        }
        existing.setConfig(value);
        this.updateById(existing);
    }

    @Override
    public SystemConfigDto getAiConfig() {
        SystemConfig entity = getByKey(SystemConfigKeys.AI);
        if (entity == null) {
            SystemConfigDto dto = new SystemConfigDto();
            dto.setConfigKey(SystemConfigKeys.AI);
            dto.setConfig(new SystemConfigValue());
            return dto;
        }
        return SystemConfig.toDto(entity);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void saveAiConfig(SystemConfigDto dto) {
        SystemConfigValue value = dto.getConfig() != null ? dto.getConfig() : new SystemConfigValue();
        value.setBaiduMapAk(null);
        trimAi(value);
        checkAi(value);
        SystemConfig existing = getByKey(SystemConfigKeys.AI);
        if (existing == null) {
            SystemConfig entity = new SystemConfig();
            entity.setId(IdWorker.getIdStr());
            entity.setConfigKey(SystemConfigKeys.AI);
            entity.setConfig(value);
            this.save(entity);
            return;
        }
        existing.setConfig(value);
        this.updateById(existing);
    }

    @Override
    public String getBaiduMapAk() {
        SystemConfigDto dto = getAppConfig();
        if (dto.getConfig() == null) {
            return "";
        }
        String ak = dto.getConfig().getBaiduMapAk();
        return StringUtils.hasText(ak) ? ak.trim() : "";
    }

    private static void trimAi(SystemConfigValue value) {
        value.setOllamaBaseUrl(trimToNull(value.getOllamaBaseUrl()));
        value.setOllamaChatModel(trimToNull(value.getOllamaChatModel()));
        value.setOllamaEmbedModel(trimToNull(value.getOllamaEmbedModel()));
        value.setPortalBaseUrl(trimToNull(value.getPortalBaseUrl()));
    }

    private static String trimToNull(String text) {
        if (!StringUtils.hasText(text)) {
            return null;
        }
        return text.trim();
    }

    private static void checkAi(SystemConfigValue value) {
        checkUrl(value.getOllamaBaseUrl(), "模型地址");
        checkUrl(value.getPortalBaseUrl(), "门户地址");
        checkRange(value.getTopK(), 1, 50, "检索条数");
        checkRange(value.getScoreMin(), 0, 1, "相似度下限");
        checkRange(value.getMemoryWindow(), 1, 50, "记忆窗口");
        checkRange(value.getFactHalfLifeDays(), 0.1, 3650, "事实半衰期");
        checkRange(value.getMaxMessageLength(), 100, 20000, "消息长度");
        checkRange(value.getMaxHistory(), 1, 100, "历史条数");
    }

    private static void checkUrl(String url, String label) {
        if (url == null) {
            return;
        }
        if (!url.startsWith("http://") && !url.startsWith("https://")) {
            throw new BusinessException(label + "要以 http:// 或 https:// 开头");
        }
    }

    private static void checkRange(Number value, double min, double max, String label) {
        if (value == null) {
            return;
        }
        double number = value.doubleValue();
        if (number < min || number > max) {
            throw new BusinessException(label + "超出范围");
        }
    }

    private SystemConfig getByKey(String configKey) {
        return this.getOne(
                new LambdaQueryWrapper<SystemConfig>()
                        .eq(SystemConfig::getConfigKey, configKey)
                        .last("LIMIT 1")
        );
    }
}
