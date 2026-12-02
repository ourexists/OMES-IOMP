package com.ourexists.omes.ai.agent.tool;

import com.ourexists.omes.ai.shared.service.PortalDispatchProxyService;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

import java.util.HashMap;
import java.util.Map;

@Component
public class DispatchSummaryTool {

    private final PortalDispatchProxyService portalDispatchProxyService;

    public DispatchSummaryTool(PortalDispatchProxyService portalDispatchProxyService) {
        this.portalDispatchProxyService = portalDispatchProxyService;
    }

    @Tool(name = "dispatch.summary", description = "查询调度汇总，返回MPS/MO规模和调度建议")
    public String queryDispatchSummary(
            @ToolParam(description = "用户问题原文", required = false) String queryText,
            @ToolParam(description = "分页大小，默认10，范围1-50", required = false) Integer pageSize
    ) {
        int size = pageSize == null ? 10 : Math.max(1, Math.min(50, pageSize));
        Map<String, Object> filters = new HashMap<>();
        filters.put("pageSize", size);
        return portalDispatchProxyService.summarizeDispatch(queryText, filters);
    }
}
