package com.ourexists.omes.ai.agent.tool;

import com.ourexists.omes.ai.shared.service.PortalPlantProxyService;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

@Component
public class OpsSummaryTool {

    private final PortalPlantProxyService portalPlantProxyService;

    public OpsSummaryTool(PortalPlantProxyService portalPlantProxyService) {
        this.portalPlantProxyService = portalPlantProxyService;
    }

    @Tool(name = "ops.summary", description = "查询当前用户的站内消息、外部同步事务和定时任务")
    public String query(
            @ToolParam(description = "分页大小，默认8，范围1-20", required = false) Integer pageSize
    ) {
        int size = pageSize == null ? 8 : pageSize;
        return portalPlantProxyService.summarizeOps(size);
    }
}
