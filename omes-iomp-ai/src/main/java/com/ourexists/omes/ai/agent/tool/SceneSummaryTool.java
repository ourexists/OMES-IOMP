package com.ourexists.omes.ai.agent.tool;

import com.ourexists.omes.ai.shared.service.PortalPlantProxyService;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

@Component
public class SceneSummaryTool {

    private final PortalPlantProxyService portalPlantProxyService;

    public SceneSummaryTool(PortalPlantProxyService portalPlantProxyService) {
        this.portalPlantProxyService = portalPlantProxyService;
    }

    @Tool(name = "scene.summary", description = "查询场景树和网关连接，返回场景名称、编号以及网关协议和连通状态")
    public String query(
            @ToolParam(description = "场景名称或编号，可选", required = false) String workshopName
    ) {
        return portalPlantProxyService.summarizeScene(workshopName);
    }
}
