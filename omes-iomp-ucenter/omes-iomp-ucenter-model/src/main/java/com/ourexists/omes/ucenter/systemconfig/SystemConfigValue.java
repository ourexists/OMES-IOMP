/*
 * Copyright (c) 2025. created by ourexists.https://gitee.com/ourexists
 */
package com.ourexists.omes.ucenter.systemconfig;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Getter;
import lombok.Setter;
import lombok.experimental.Accessors;

/**
 * 系统配置 JSON 内容（存于 t_system_config.config）。
 */
@Schema(description = "系统配置内容(JSON)")
@Getter
@Setter
@Accessors(chain = true)
public class SystemConfigValue {

    @Schema(description = "百度地图浏览器端 AK")
    private String baiduMapAk;

    @Schema(description = "对话与向量的 OpenAI 兼容地址")
    private String ollamaBaseUrl;

    @Schema(description = "对话模型")
    private String ollamaChatModel;

    @Schema(description = "向量模型")
    private String ollamaEmbedModel;

    @Schema(description = "AI 访问门户的地址")
    private String portalBaseUrl;

    @Schema(description = "知识检索条数")
    private Integer topK;

    @Schema(description = "知识检索余弦相似度下限，0 到 1")
    private Double scoreMin;

    @Schema(description = "带入对话的最近消息条数")
    private Integer memoryWindow;

    @Schema(description = "长期事实半衰期（天）")
    private Double factHalfLifeDays;

    @Schema(description = "单条消息最大字数")
    private Integer maxMessageLength;

    @Schema(description = "会话保留的历史条数上限")
    private Integer maxHistory;
}
