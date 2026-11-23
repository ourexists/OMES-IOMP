package com.ourexists.omes.portal.device.protocol;

import com.alibaba.fastjson2.JSON;
import com.alibaba.fastjson2.JSONObject;
import org.springframework.util.StringUtils;

/**
 * MQTT 回写配置，存在网关 params.write（亦可平铺 writeEnabled / writeCommandTopic / gatewayId）。
 * 默认关闭；开启后向 write.topic 发布控制报文。
 */
public final class MqttWriteConfig {

    public static final String DEFAULT_DGW_TOPIC = "omes/dgw/{gatewayId}/write/command";

    private final boolean enabled;
    private final String topic;
    private final String gatewayId;

    private MqttWriteConfig(boolean enabled, String topic, String gatewayId) {
        this.enabled = enabled;
        this.topic = topic;
        this.gatewayId = gatewayId;
    }

    public static MqttWriteConfig disabled() {
        return new MqttWriteConfig(false, null, null);
    }

    public static MqttWriteConfig from(String params) {
        if (!StringUtils.hasText(params)) {
            return disabled();
        }
        try {
            JSONObject root = JSON.parseObject(params);
            if (root == null) {
                return disabled();
            }
            JSONObject write = root.getJSONObject("write");
            Boolean enabled = null;
            String topic = null;
            String gatewayId = null;
            if (write != null) {
                if (write.containsKey("enabled")) {
                    enabled = write.getBoolean("enabled");
                }
                topic = text(write.getString("topic"));
                if (topic == null) {
                    topic = text(write.getString("writeCommandTopic"));
                }
                gatewayId = text(write.getString("gatewayId"));
            }
            if (enabled == null && root.containsKey("writeEnabled")) {
                enabled = root.getBoolean("writeEnabled");
            }
            if (topic == null) {
                topic = text(root.getString("writeCommandTopic"));
            }
            if (gatewayId == null) {
                gatewayId = text(root.getString("gatewayId"));
            }
            // 旧配置只有平铺 gatewayId/writeCommandTopic、没有 write 块时视为已开启
            if (enabled == null && write == null && !root.containsKey("writeEnabled")) {
                enabled = StringUtils.hasText(topic) || StringUtils.hasText(gatewayId);
            }
            return new MqttWriteConfig(Boolean.TRUE.equals(enabled), topic, gatewayId);
        } catch (Exception e) {
            return disabled();
        }
    }

    /**
     * 解析实际发布主题。DGW 可空 topic + gatewayId → 默认模板。
     *
     * @param dgwDefault 为 true 时允许缺省 topic 使用 {@link #DEFAULT_DGW_TOPIC}
     */
    public String resolveTopic(boolean dgwDefault) {
        String template = topic;
        if (!StringUtils.hasText(template)) {
            if (!dgwDefault) {
                return null;
            }
            template = DEFAULT_DGW_TOPIC;
        }
        if (template.contains("{gatewayId}")) {
            if (!StringUtils.hasText(gatewayId)) {
                return null;
            }
            return template.replace("{gatewayId}", sanitize(gatewayId));
        }
        return template.trim();
    }

    public boolean isEnabled() {
        return enabled;
    }

    public String getTopic() {
        return topic;
    }

    public String getGatewayId() {
        return gatewayId;
    }

    private static String text(String value) {
        return StringUtils.hasText(value) ? value.trim() : null;
    }

    private static String sanitize(String raw) {
        return raw.trim().replaceAll("[^A-Za-z0-9._-]", "_");
    }
}
