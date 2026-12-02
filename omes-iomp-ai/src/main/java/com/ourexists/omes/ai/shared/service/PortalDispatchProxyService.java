package com.ourexists.omes.ai.shared.service;

import com.ourexists.omes.ai.web.BusinessException;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

@Service
public class PortalDispatchProxyService {

    private final PortalHttpClient portalHttpClient;

    public PortalDispatchProxyService(PortalHttpClient portalHttpClient) {
        this.portalHttpClient = portalHttpClient;
    }

    public String summarizeDispatch(String queryText, Map<String, Object> filters) {
        String keyword = firstNonBlank(
                asText(filters, "productName"),
                normalizeKeyword(queryText)
        );
        int pageSize = clamp(asInt(filters, "pageSize", 10), 1, 50);
        List<?> mpsList = callList("/mps/selectByPage", buildMpsQuery(keyword, pageSize));
        List<?> moList = callList("/mo/selectByPage", buildMoQuery(keyword, pageSize));
        return "调度视图汇总：MPS计划 " + mpsList.size() + " 条，MO工单 " + moList.size()
                + " 条。可继续执行插队(jumpQueue)、入队(joinQueue)、调优优先级(changePriority)。";
    }

    private Map<String, Object> buildMpsQuery(String keyword, int pageSize) {
        Map<String, Object> payload = new HashMap<>();
        payload.put("page", 1);
        payload.put("pageSize", pageSize);
        payload.put("queryMO", true);
        if (!keyword.isBlank()) {
            payload.put("moCode", keyword);
            payload.put("productName", keyword);
        }
        return payload;
    }

    private Map<String, Object> buildMoQuery(String keyword, int pageSize) {
        Map<String, Object> payload = new HashMap<>();
        payload.put("page", 1);
        payload.put("pageSize", pageSize);
        payload.put("queryDetail", false);
        if (!keyword.isBlank()) {
            payload.put("selfCode", keyword);
            payload.put("productName", keyword);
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
        return new ArrayList<>(list);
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
        if (filters == null || key == null) {
            return defaultValue;
        }
        Object value = filters.get(key);
        if (value instanceof Number number) {
            return number.intValue();
        }
        if (value == null) {
            return defaultValue;
        }
        try {
            return Integer.parseInt(String.valueOf(value).trim());
        } catch (Exception ignored) {
            return defaultValue;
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
