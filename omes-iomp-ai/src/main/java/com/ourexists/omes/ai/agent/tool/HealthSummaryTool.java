package com.ourexists.omes.ai.agent.tool;

import com.ourexists.omes.ai.shared.service.PortalPlantProxyService;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

@Component
public class HealthSummaryTool {

    private final PortalPlantProxyService portalPlantProxyService;

    public HealthSummaryTool(PortalPlantProxyService portalPlantProxyService) {
        this.portalPlantProxyService = portalPlantProxyService;
    }

    @Tool(name = "health.summary", description = "按设备编号查询最新健康得分和等级；没有编号时只返回评分模板名称")
    public String query(
            @ToolParam(description = "设备编号，可选", required = false) String sn
    ) {
        return portalPlantProxyService.summarizeHealth(sn);
    }
}
