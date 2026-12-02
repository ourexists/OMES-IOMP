package com.ourexists.omes.ai.agent.tool;

import com.ourexists.omes.ai.agent.model.AgentToolResult;
import com.ourexists.omes.ai.shared.service.PortalDeviceDataProxyService;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

import java.util.HashMap;
import java.util.Map;

@Component
public class AlarmSummaryTool {

    private final PortalDeviceDataProxyService portalDeviceDataProxyService;

    public AlarmSummaryTool(PortalDeviceDataProxyService portalDeviceDataProxyService) {
        this.portalDeviceDataProxyService = portalDeviceDataProxyService;
    }

    @Tool(name = "alarm.summary", description = "查询设备告警记录汇总，按时间范围返回告警条数")
    public AgentToolResult query(
            @ToolParam(description = "用户原始问题", required = false) String queryText,
            @ToolParam(description = "设备编号，可选", required = false) String sn,
            @ToolParam(description = "统计天数，范围1-30，默认7", required = false) Integer days,
            @ToolParam(description = "分页大小，范围1-50，默认10", required = false) Integer pageSize
    ) {
        Map<String, Object> filters = new HashMap<>();
        if (sn != null && !sn.isBlank()) {
            filters.put("sn", sn.trim());
        }
        filters.put("days", days == null ? 7 : days);
        filters.put("pageSize", pageSize == null ? 10 : pageSize);
        String summary = portalDeviceDataProxyService.summarizeAlarm(queryText, filters);
        Map<String, Object> data = new HashMap<>();
        data.put("queryText", queryText);
        data.put("sn", sn);
        data.put("summary", summary);
        AgentToolResult result = new AgentToolResult();
        result.setToolName("alarm.summary");
        result.setSuccess(true);
        result.setMessage("告警汇总完成");
        result.setData(data);
        return result;
    }
}
