package com.ourexists.omes.ai.shared.service;

import com.ourexists.omes.ai.web.BusinessException;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.stereotype.Service;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

@Service
public class PortalPlantProxyService {

    private final PortalHttpClient portalHttpClient;

    public PortalPlantProxyService(PortalHttpClient portalHttpClient) {
        this.portalHttpClient = portalHttpClient;
    }

    public String summarizeScene(String workshopName) {
        List<?> tree = getList("/workshop/selectTree", Map.of());
        List<String> scenes = new ArrayList<>();
        collectScenes(tree, scenes);
        String needle = workshopName == null ? "" : workshopName.trim();
        List<String> matched = needle.isEmpty() ? scenes : scenes.stream().filter(item -> item.contains(needle)).toList();
        List<?> gateways = postList("/gateway/selectByPage", page(20));
        StringBuilder text = new StringBuilder();
        text.append("场景节点 ").append(matched.size()).append(" 个");
        int shown = 0;
        for (String scene : matched) {
            if (shown >= 12) {
                break;
            }
            text.append("\n- ").append(scene);
            shown++;
        }
        if (matched.size() > shown) {
            text.append("\n其余 ").append(matched.size() - shown).append(" 个未列出");
        }
        text.append('\n').append(PortalRows.brief("网关", gateways, 8, "serverName", "protocol", "enabled", "linkState"));
        text.append("\nenabled=true 表示连接已启用。linkState：up 已连通，down 连不上，pending 尚未得到第一次通信结果。");
        return text.toString();
    }

    public String summarizeHealth(String sn) {
        String code = sn == null ? "" : sn.trim();
        if (code.isEmpty()) {
            List<?> templates = getList("/equipHealth/listTemplates", Map.of());
            return PortalRows.brief("健康评分模板", templates, 8, "name")
                    + "\n未提供设备编号，不能查询单台得分。";
        }
        Object data = dataOf(portalHttpClient.get("/equipHealth/getLatestBySn", Map.of("sn", code)));
        if (!(data instanceof Map<?, ?> raw) || raw.isEmpty()) {
            return "没有查到设备 " + code + " 的健康评分。";
        }
        return healthLine(raw);
    }

    public String summarizeInspectionWork(String name, int pageSize) {
        int size = clamp(pageSize);
        Map<String, Object> taskQuery = page(size);
        Map<String, Object> planQuery = page(size);
        String keyword = name == null ? "" : name.trim();
        if (!keyword.isEmpty()) {
            taskQuery.put("planName", keyword);
            planQuery.put("name", keyword);
        }
        List<?> tasks = postList("/inspection/task/selectByPage", taskQuery);
        List<?> plans = postList("/inspection/plan/selectByPage", planQuery);
        return PortalRows.brief("巡检任务", tasks, 8, "planName", "statusDesc", "status", "workshopName", "scheduledTime", "executorName")
                + "\n任务状态：0待执行，1执行中，2已完成，3已逾期。"
                + "\n" + PortalRows.brief("巡检计划", plans, 8, "name", "cycleTypeDesc", "cycleType", "status", "templateName")
                + "\n计划周期：1每日，2每周，3每月。以上为查询结果，不能在这里派工或改计划。";
    }

    public String summarizeProduction(String keyword, int pageSize) {
        int size = clamp(pageSize);
        Map<String, Object> query = namedQuery(keyword, size);
        List<?> lines = postList("/line/selectByPage", query);
        List<?> materials = postList("/mat/selectByPage", namedQuery(keyword, size));
        List<?> boms = postList("/BOM/selectByPage", namedQuery(keyword, size));
        return PortalRows.brief("产线", lines, 8, "name", "selfCode", "productName", "materialName", "versionNo")
                + "\n" + PortalRows.brief("原料", materials, 8, "name", "selfCode", "classifyCode")
                + "\n" + PortalRows.brief("BOM", boms, 8, "name", "selfCode", "typeDesc", "classifyCode")
                + "\n以上为档案查询，不能在这里下载工艺或改配方。";
    }

    public String summarizeOps(int pageSize) {
        int size = clamp(pageSize);
        Map<String, Object> messages = page(size);
        messages.put("platform", currentPlatform());
        messages.put("limitCurrentUser", true);
        List<?> messageRows = postList("/message/selectByPage", messages);
        List<?> syncRows = postList("/sync/selectByPage", page(size));
        List<?> taskRows = postList("/task/selectByPage", page(size));
        return PortalRows.brief("站内消息", messageRows, 8, "title", "type", "readStatus", "createdTime")
                + "\n消息 type：0普通，1告警。readStatus：0未读，1已读。"
                + "\n" + PortalRows.brief("同步事务", syncRows, 8, "syncTx", "status", "createdTime")
                + "\n" + PortalRows.brief("定时任务", taskRows, 8, "name", "type", "cron", "status", "statusDesc")
                + "\n定时任务 status：0停止，1运行。以上为查询结果，不能在这里启停任务或重入同步。";
    }

    static String healthLine(Map<?, ?> row) {
        String level = text(row, "healthLevelDesc");
        if (level.isBlank()) {
            level = PortalRows.label(row.get("healthLevel"), "健康", "关注", "预警", "故障");
        }
        return "设备 " + text(row, "sn")
                + " 得分 " + text(row, "score")
                + "，等级 " + level
                + "，告警次数 " + text(row, "alarmCount")
                + "，统计时间 " + text(row, "statTime");
    }

    static void collectScenes(Object node, List<String> out) {
        if (node instanceof List<?> list) {
            for (Object item : list) {
                collectScenes(item, out);
            }
            return;
        }
        if (!(node instanceof Map<?, ?> map)) {
            return;
        }
        String name = text(map, "name");
        String code = text(map, "selfCode");
        if (!name.isBlank() || !code.isBlank()) {
            out.add((name + " " + code).trim());
        }
        collectScenes(map.get("children"), out);
    }

    private Map<String, Object> namedQuery(String keyword, int pageSize) {
        Map<String, Object> payload = page(pageSize);
        String text = keyword == null ? "" : keyword.trim();
        if (text.isEmpty()) {
            return payload;
        }
        if (PortalDeviceDataProxyService.looksLikeEquipCode(text)) {
            payload.put("selfCode", text);
        } else {
            payload.put("name", text);
        }
        return payload;
    }

    private Map<String, Object> page(int pageSize) {
        Map<String, Object> payload = new HashMap<>();
        payload.put("page", 1);
        payload.put("pageSize", pageSize);
        return payload;
    }

    private List<?> postList(String path, Map<String, Object> body) {
        return PortalRows.asList(dataOf(portalHttpClient.post(path, body)));
    }

    private List<?> getList(String path, Map<String, ?> query) {
        return PortalRows.asList(dataOf(portalHttpClient.get(path, query)));
    }

    private Object dataOf(Map<String, Object> response) {
        if (response == null) {
            throw new BusinessException("portal接口无响应");
        }
        Object code = response.get("code");
        if (!(code instanceof Number) || ((Number) code).intValue() != 200) {
            throw new BusinessException(String.valueOf(response.getOrDefault("msg", "portal接口调用失败")));
        }
        return response.get("data");
    }

    private int clamp(int pageSize) {
        return Math.max(1, Math.min(20, pageSize));
    }

    private String currentPlatform() {
        ServletRequestAttributes attrs = (ServletRequestAttributes) RequestContextHolder.getRequestAttributes();
        if (attrs != null) {
            HttpServletRequest request = attrs.getRequest();
            String platform = request.getHeader("x-era-platform");
            if (platform != null && !platform.isBlank()) {
                return platform.trim();
            }
        }
        return "mes-edge";
    }

    private static String text(Map<?, ?> map, String key) {
        Object value = map.get(key);
        return value == null ? "" : String.valueOf(value).trim();
    }
}
