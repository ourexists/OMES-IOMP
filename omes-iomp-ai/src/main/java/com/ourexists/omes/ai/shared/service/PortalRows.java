package com.ourexists.omes.ai.shared.service;

import java.util.List;
import java.util.Map;

final class PortalRows {

    private PortalRows() {
    }

    static List<?> asList(Object data) {
        if (data instanceof List<?> list) {
            return list;
        }
        return List.of();
    }

    static String brief(String title, List<?> rows, int limit, String... keys) {
        int size = rows == null ? 0 : rows.size();
        StringBuilder text = new StringBuilder(title).append(' ').append(size).append(" 条");
        if (rows == null || rows.isEmpty() || limit <= 0) {
            return text.toString();
        }
        int shown = 0;
        for (Object row : rows) {
            if (shown >= limit || !(row instanceof Map<?, ?> map)) {
                if (shown >= limit) {
                    break;
                }
                continue;
            }
            String line = join(map, keys);
            if (line.isBlank()) {
                continue;
            }
            text.append("\n- ").append(line);
            shown++;
        }
        return text.toString();
    }

    static String label(Object code, String... labels) {
        Integer index = asInt(code);
        if (index == null || index < 0 || index >= labels.length) {
            return code == null ? "" : String.valueOf(code);
        }
        return labels[index];
    }

    private static String join(Map<?, ?> map, String... keys) {
        StringBuilder line = new StringBuilder();
        for (String key : keys) {
            Object value = map.get(key);
            if (value == null || value instanceof Map || value instanceof List) {
                continue;
            }
            String text = String.valueOf(value).replaceAll("\\s+", " ").trim();
            if (text.isEmpty()) {
                continue;
            }
            if (text.length() > 80) {
                text = text.substring(0, 80);
            }
            if (!line.isEmpty()) {
                line.append('，');
            }
            line.append(key).append('=').append(text);
        }
        return line.toString();
    }

    private static Integer asInt(Object value) {
        if (value instanceof Number number) {
            return number.intValue();
        }
        if (value == null) {
            return null;
        }
        try {
            return Integer.parseInt(String.valueOf(value).trim());
        } catch (NumberFormatException ignored) {
            return null;
        }
    }
}
