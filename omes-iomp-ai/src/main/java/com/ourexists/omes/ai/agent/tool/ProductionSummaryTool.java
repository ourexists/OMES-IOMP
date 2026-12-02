package com.ourexists.omes.ai.agent.tool;

import com.ourexists.omes.ai.shared.service.PortalPlantProxyService;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

@Component
public class ProductionSummaryTool {

    private final PortalPlantProxyService portalPlantProxyService;

    public ProductionSummaryTool(PortalPlantProxyService portalPlantProxyService) {
        this.portalPlantProxyService = portalPlantProxyService;
    }

    @Tool(name = "production.summary", description = "查询产线、原料和BOM档案")
    public String query(
            @ToolParam(description = "名称或编号，可选", required = false) String keyword,
            @ToolParam(description = "分页大小，默认8，范围1-20", required = false) Integer pageSize
    ) {
        int size = pageSize == null ? 8 : pageSize;
        return portalPlantProxyService.summarizeProduction(keyword, size);
    }
}
