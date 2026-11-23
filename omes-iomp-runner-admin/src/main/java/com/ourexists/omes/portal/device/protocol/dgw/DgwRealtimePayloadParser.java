package com.ourexists.omes.portal.device.protocol.dgw;

import com.alibaba.fastjson2.JSONObject;
import org.springframework.util.StringUtils;

import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 解析 DGW 北向设备报文（与 MQTT Outbox 载荷同形）。
 * <ul>
 *   <li>{@code snapshot}：本设备 points 全量覆盖解析结果</li>
 *   <li>{@code change}：只带本窗口变化点，调用方应合并到已有缓存值</li>
 *   <li>无 messageType：按 snapshot 处理（HTTP /device/realtime/list）</li>
 * </ul>
 */
public final class DgwRealtimePayloadParser {

    public static final String TYPE_SNAPSHOT = "snapshot";
    public static final String TYPE_CHANGE = "change";

    private DgwRealtimePayloadParser() {
    }

    public static ParsedDevice parse(JSONObject device) {
        if (device == null) {
            return null;
        }
        String deviceId = text(device, "deviceId");
        String deviceCode = text(device, "deviceCode");
        if (!StringUtils.hasText(deviceCode)) {
            deviceCode = text(device, "selfCode");
        }
        String messageType = text(device, "messageType");
        if (!StringUtils.hasText(messageType)) {
            messageType = TYPE_SNAPSHOT;
        }
        String messageId = text(device, "messageId");
        boolean online = device.getBooleanValue("online");
        if (!device.containsKey("online")) {
            online = true;
        }
        Map<String, Object> values = pointValues(device.getJSONObject("points"));
        return new ParsedDevice(deviceId, deviceCode, messageType, messageId, online, values);
    }

    /**
     * change：在上一份点值上覆盖出现的点；snapshot：直接用本包 points。
     */
    public static Map<String, Object> mergeValues(String messageType, Map<String, Object> previous, Map<String, Object> incoming) {
        Map<String, Object> next = incoming != null ? incoming : Map.of();
        if (TYPE_CHANGE.equalsIgnoreCase(messageType)) {
            Map<String, Object> merged = new LinkedHashMap<>();
            if (previous != null) {
                merged.putAll(previous);
            }
            merged.putAll(next);
            return merged;
        }
        return new LinkedHashMap<>(next);
    }

    public static Map<String, Object> pointValues(JSONObject points) {
        if (points == null || points.isEmpty()) {
            return Collections.emptyMap();
        }
        Map<String, Object> values = new HashMap<>();
        for (String key : points.keySet()) {
            JSONObject point = points.getJSONObject(key);
            if (point == null) {
                continue;
            }
            if (StringUtils.hasText(point.getString("error"))) {
                continue;
            }
            Integer quality = point.getInteger("quality");
            if (quality != null && quality != 0) {
                continue;
            }
            Object value = point.get("value");
            if (value == null) {
                continue;
            }
            String code = text(point, "variableCode");
            if (!StringUtils.hasText(code)) {
                code = key;
            }
            values.put(code, value);
            if (!code.equals(key)) {
                values.putIfAbsent(key, value);
            }
        }
        return values;
    }

    private static String text(JSONObject object, String field) {
        if (object == null) {
            return null;
        }
        String value = object.getString(field);
        return StringUtils.hasText(value) ? value.trim() : null;
    }

    public record ParsedDevice(
            String deviceId,
            String deviceCode,
            String messageType,
            String messageId,
            boolean online,
            Map<String, Object> values
    ) {
        public boolean change() {
            return TYPE_CHANGE.equalsIgnoreCase(messageType);
        }

        public boolean snapshot() {
            return !change();
        }
    }
}
