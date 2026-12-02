package com.ourexists.omes.ai.shared.service;

import com.ourexists.omes.ai.web.BusinessException;
import org.springframework.stereotype.Service;

import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

@Service
public class PortalDeviceDataProxyService {

    private static final DateTimeFormatter PORTAL_TIME = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")
            .withZone(ZoneId.of("GMT+8"));

    private final PortalHttpClient portalHttpClient;

    public PortalDeviceDataProxyService(PortalHttpClient portalHttpClient) {
        this.portalHttpClient = portalHttpClient;
    }

    public String summarizeDevice(String queryText, Map<String, Object> filters) {
        String keyword = deviceKeyword(queryText, filters);
        int pageSize = clamp(asInt(filters, "pageSize", 10), 1, 50);
        int days = clamp(asInt(filters, "days", 7), 1, 30);
        List<?> equipList = callList("/equip/selectByPage", buildEquipQuery(keyword, pageSize));
        Map<String, Object> realtime = callMap("/equip/countRealtime", buildEquipQuery(keyword, pageSize));
        List<?> inspectRecords = callList("/inspection/record/selectByPage", buildInspectRecordQuery(keyword, pageSize, days));
        return "设备实时：总数 " + realtime.getOrDefault("total", equipList.size())
                + "，在线 " + realtime.getOrDefault("online", 0)
                + "，离线 " + realtime.getOrDefault("offline", 0)
                + "，运行 " + realtime.getOrDefault("run", 0)
                + "，停止 " + realtime.getOrDefault("stopped", 0)
                + "，告警 " + realtime.getOrDefault("alarm", 0)
                + "。\n" + PortalRows.brief("设备", equipList, 8, "name", "selfCode", "onlineState", "runState", "alarmState")
                + "\n在线、运行、告警状态：1为是，0为否。"
                + "\n" + PortalRows.brief("点检记录", inspectRecords, 5, "equipName", "score", "recordTime");
    }

    public String summarizeAlarm(String queryText, Map<String, Object> filters) {
        int pageSize = clamp(asInt(filters, "pageSize", 10), 1, 50);
        int days = clamp(asInt(filters, "days", 7), 1, 30);
        String sn = firstNonBlank(asText(filters, "sn"), asText(filters, "equipSn"));
        if (sn.isBlank()) {
            String keyword = normalizeKeyword(queryText);
            if (looksLikeEquipCode(keyword)) {
                sn = keyword;
            }
        }
        List<?> alarms = callList("/equipRecordAlarm/selectByPage", buildAlarmQuery(sn, pageSize, days, filters));
        return "告警汇总：近 " + days + " 天 " + PortalRows.brief("告警", alarms, 8, "sn", "reason", "level", "state", "startTime")
                + "\n等级：0轻微，1一般，2严重，3故障。不要猜测根因。";
    }

    String deviceKeyword(String queryText, Map<String, Object> filters) {
        String named = firstNonBlank(asText(filters, "equipName"), asText(filters, "equipSn"));
        if (!named.isBlank()) {
            return named;
        }
        String text = normalizeKeyword(queryText);
        return looksLikeEquipCode(text) ? text : "";
    }

    Map<String, Object> buildEquipQuery(String keyword, int pageSize) {
        Map<String, Object> payload = new HashMap<>();
        payload.put("page", 1);
        payload.put("pageSize", pageSize);
        payload.put("needRealtime", true);
        if (keyword != null && !keyword.isBlank()) {
            if (looksLikeEquipCode(keyword)) {
                payload.put("selfCode", keyword);
            } else {
                payload.put("name", keyword);
            }
        }
        return payload;
    }

    Map<String, Object> buildInspectRecordQuery(String keyword, int pageSize, int days) {
        int actualDays = Math.max(1, days);
        Instant end = Instant.now();
        Instant start = end.minusSeconds(actualDays * 24L * 3600L);
        Map<String, Object> payload = new HashMap<>();
        payload.put("page", 1);
        payload.put("pageSize", pageSize);
        payload.put("recordTimeStart", PORTAL_TIME.format(start));
        payload.put("recordTimeEnd", PORTAL_TIME.format(end));
        if (keyword != null && !keyword.isBlank()) {
            payload.put("equipName", keyword);
        }
        return payload;
    }

    static boolean looksLikeEquipCode(String keyword) {
        if (keyword == null || keyword.isBlank()) {
            return false;
        }
        for (int i = 0; i < keyword.length(); ) {
            int codePoint = keyword.codePointAt(i);
            if (Character.isWhitespace(codePoint) || Character.UnicodeScript.of(codePoint) == Character.UnicodeScript.HAN) {
                return false;
            }
            i += Character.charCount(codePoint);
        }
        return true;
    }

    private Map<String, Object> buildAlarmQuery(String sn, int pageSize, int days, Map<String, Object> filters) {
        Instant end = Instant.now();
        Instant start = end.minusSeconds(Math.max(1, days) * 24L * 3600L);
        Map<String, Object> payload = new HashMap<>();
        payload.put("page", 1);
        payload.put("pageSize", pageSize);
        payload.put("startDate", PORTAL_TIME.format(start));
        payload.put("endDate", PORTAL_TIME.format(end));
        if (sn != null && !sn.isBlank()) {
            payload.put("sn", sn);
        }
        Integer state = asInteger(filters == null ? null : filters.get("state"));
        if (state != null) {
            payload.put("state", state);
        }
        return payload;
    }

    private List<?> callList(String path, Map<String, Object> payload) {
        Map<String, Object> response = portalHttpClient.post(path, payload);
        if (response == null) {
            return List.of();
        }
        Object code = response.get("code");
        if (!(code instanceof Number) || ((Number) code).intValue() != 200) {
            throw new BusinessException(String.valueOf(response.getOrDefault("msg", "portal接口调用失败")));
        }
        Object data = response.get("data");
        if (!(data instanceof List<?> list)) {
            return List.of();
        }
        return list;
    }

    private Map<String, Object> callMap(String path, Map<String, Object> payload) {
        Map<String, Object> response = portalHttpClient.post(path, payload);
        if (response == null) {
            return Map.of();
        }
        Object code = response.get("code");
        if (!(code instanceof Number) || ((Number) code).intValue() != 200) {
            throw new BusinessException(String.valueOf(response.getOrDefault("msg", "portal接口调用失败")));
        }
        Object data = response.get("data");
        if (!(data instanceof Map<?, ?> raw)) {
            return Map.of();
        }
        Map<String, Object> map = new HashMap<>();
        for (Map.Entry<?, ?> entry : raw.entrySet()) {
            map.put(String.valueOf(entry.getKey()), entry.getValue());
        }
        return map;
    }

    private String normalizeKeyword(String queryText) {
        if (queryText == null) {
            return "";
        }
        String compact = queryText.replaceAll("\\s+", " ").trim();
        if (compact.length() <= 32) {
            return compact;
        }
        return compact.substring(0, 32);
    }

    private String asText(Map<String, Object> filters, String key) {
        if (filters == null || key == null) {
            return "";
        }
        Object value = filters.get(key);
        if (value == null) {
            return "";
        }
        return String.valueOf(value).trim();
    }

    private int asInt(Map<String, Object> filters, String key, int defaultValue) {
        Integer value = asInteger(filters == null ? null : filters.get(key));
        return value == null ? defaultValue : value;
    }

    private Integer asInteger(Object value) {
        if (value instanceof Number number) {
            return number.intValue();
        }
        if (value == null) {
            return null;
        }
        try {
            return Integer.parseInt(String.valueOf(value).trim());
        } catch (Exception ignored) {
            return null;
        }
    }

    private int clamp(int value, int min, int max) {
        return Math.max(min, Math.min(max, value));
    }

    private String firstNonBlank(String... values) {
        if (values == null) {
            return "";
        }
        for (String value : values) {
            if (value != null && !value.isBlank()) {
                return value;
            }
        }
        return "";
    }
}
