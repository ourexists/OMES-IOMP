package com.ourexists.omes.ai.agent.tool;

import com.ourexists.omes.ai.shared.service.PortalPlantProxyService;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

@Component
public class InspectionWorkTool {

    private final PortalPlantProxyService portalPlantProxyService;

    public InspectionWorkTool(PortalPlantProxyService portalPlantProxyService) {
        this.portalPlantProxyService = portalPlantProxyService;
    }

    @Tool(name = "inspection.work", description = "查询巡检任务和巡检计划，返回状态、场景、周期和执行人")
    public String query(
            @ToolParam(description = "计划名称，可选", required = false) String planName,
            @ToolParam(description = "分页大小，默认8，范围1-20", required = false) Integer pageSize
    ) {
        int size = pageSize == null ? 8 : pageSize;
        return portalPlantProxyService.summarizeInspectionWork(planName, size);
    }
}
