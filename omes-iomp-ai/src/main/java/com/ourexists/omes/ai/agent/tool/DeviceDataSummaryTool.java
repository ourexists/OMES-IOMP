package com.ourexists.omes.ai.agent.tool;

import com.ourexists.omes.ai.agent.model.AgentToolResult;
import com.ourexists.omes.ai.shared.service.PortalDeviceDataProxyService;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

import java.util.HashMap;
import java.util.Map;

@Component
public class DeviceDataSummaryTool {

    private final PortalDeviceDataProxyService portalDeviceDataProxyService;

    public DeviceDataSummaryTool(PortalDeviceDataProxyService portalDeviceDataProxyService) {
        this.portalDeviceDataProxyService = portalDeviceDataProxyService;
    }

    @Tool(name = "device.data.summary", description = "查询设备台账和实时统计，返回总数、在线、离线、运行、停止、告警，以及当前页设备和附带的点检记录")
    public AgentToolResult query(
            @ToolParam(description = "用户原话。统计全部设备时不要把整句问题当成设备名", required = false) String queryText,
            @ToolParam(description = "设备名称。用户没有点名某台设备时留空", required = false) String equipName,
            @ToolParam(description = "设备编码。用户没有点名某台设备时留空", required = false) String equipSn,
            @ToolParam(description = "统计天数，范围1-30，默认7", required = false) Integer days,
            @ToolParam(description = "分页大小，范围1-50，默认10", required = false) Integer pageSize
    ) {
        Map<String, Object> filters = new HashMap<>();
        if (equipName != null && !equipName.isBlank()) {
            filters.put("equipName", equipName.trim());
        }
        if (equipSn != null && !equipSn.isBlank()) {
            filters.put("equipSn", equipSn.trim());
        }
        filters.put("days", normalize(days, 7, 1, 30));
        filters.put("pageSize", normalize(pageSize, 10, 1, 50));

        String summary = portalDeviceDataProxyService.summarizeDevice(queryText, filters);
        Map<String, Object> data = new HashMap<>();
        data.put("queryText", queryText);
        data.put("equipName", equipName);
        data.put("equipSn", equipSn);
        data.put("days", filters.get("days"));
        data.put("pageSize", filters.get("pageSize"));
        data.put("summary", summary);

        AgentToolResult result = new AgentToolResult();
        result.setToolName("device.data.summary");
        result.setSuccess(true);
        result.setMessage("设备数据汇总完成");
        result.setData(data);
        return result;
    }

    private int normalize(Integer value, int defaultValue, int min, int max) {
        int actual = value == null ? defaultValue : value;
        return Math.max(min, Math.min(max, actual));
    }
}
