package com.ourexists.omes.ai.agent.tool;

import com.ourexists.omes.ai.knowledge.model.InspectionReportRequest;
import com.ourexists.omes.ai.agent.model.AgentToolResult;
import com.ourexists.omes.ai.knowledge.model.InspectRecordDto;
import com.ourexists.omes.ai.shared.service.InspectionRecordQueryService;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

@Component
public class InspectionQueryTool {

    private final InspectionRecordQueryService queryService;

    public InspectionQueryTool(InspectionRecordQueryService queryService) {
        this.queryService = queryService;
    }

    @Tool(name = "inspection.query", description = "查询巡检记录并统计异常数量")
    public AgentToolResult query(
            @ToolParam(description = "查询天数，默认 7", required = false) Integer days,
            @ToolParam(description = "返回记录上限", required = false) Integer limit,
            @ToolParam(description = "任务 ID，可选", required = false) String taskId,
            @ToolParam(description = "设备名称，可选", required = false) String equipName,
            @ToolParam(description = "是否仅返回异常记录", required = false) Boolean includeOnlyAbnormal
    ) {
        InspectionReportRequest request = new InspectionReportRequest();
        request.setDays(days);
        request.setLimit(limit);
        request.setTaskId(taskId);
        request.setEquipName(equipName);
        request.setIncludeOnlyAbnormal(includeOnlyAbnormal);

        List<InspectRecordDto> records = queryService.listRecords(request);
        List<InspectRecordDto> filtered = queryService.filterAbnormal(records, request.getIncludeOnlyAbnormal());

        Map<String, Object> data = new HashMap<>();
        data.put("recordCount", filtered.size());
        data.put("abnormalCount", queryService.countAbnormal(filtered));
        data.put("taskId", request.getTaskId());
        data.put("equipName", request.getEquipName());

        AgentToolResult result = new AgentToolResult();
        result.setToolName("inspection.query");
        result.setSuccess(true);
        result.setMessage("巡检记录查询完成");
        result.setData(data);
        return result;
    }
}
