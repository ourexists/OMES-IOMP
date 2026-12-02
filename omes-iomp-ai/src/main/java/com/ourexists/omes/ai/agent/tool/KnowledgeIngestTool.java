package com.ourexists.omes.ai.agent.tool;

import com.ourexists.omes.ai.agent.model.AgentToolResult;
import com.ourexists.omes.ai.knowledge.model.KnowledgeIngestRequest;
import com.ourexists.omes.ai.knowledge.service.InspectionKnowledgeAppService;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

import java.util.HashMap;
import java.util.Map;

@Component
public class KnowledgeIngestTool {

    private final InspectionKnowledgeAppService knowledgeService;

    public KnowledgeIngestTool(InspectionKnowledgeAppService knowledgeService) {
        this.knowledgeService = knowledgeService;
    }

    @Tool(name = "knowledge.ingest", description = "向知识库写入结构化或非结构化内容")
    public AgentToolResult ingest(
            @ToolParam(description = "知识类型，structured 或 unstructured", required = false) String knowledgeType,
            @ToolParam(description = "知识来源名称，可选", required = false) String sourceName,
            @ToolParam(description = "非结构化文本内容", required = false) String textContent,
            @ToolParam(description = "结构化 JSON 内容", required = false) String structuredContent
    ) {
        KnowledgeIngestRequest request = new KnowledgeIngestRequest();
        request.setKnowledgeType(knowledgeType);
        request.setSourceName(sourceName);
        request.setTextContent(textContent);
        request.setStructuredContent(structuredContent);

        int ingested = knowledgeService.ingestKnowledge(request);
        Map<String, Object> data = new HashMap<>();
        data.put("ingested", ingested);
        data.put("provider", knowledgeService.providerSummary());
        data.put("source", "local");

        AgentToolResult result = new AgentToolResult();
        result.setToolName("knowledge.ingest");
        result.setSuccess(true);
        result.setMessage("知识入库完成");
        result.setData(data);
        return result;
    }
}
