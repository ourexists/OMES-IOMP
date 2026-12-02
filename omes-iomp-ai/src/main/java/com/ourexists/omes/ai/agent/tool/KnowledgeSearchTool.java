package com.ourexists.omes.ai.agent.tool;

import com.ourexists.omes.ai.knowledge.service.InspectionKnowledgeAppService;
import com.ourexists.omes.ai.agent.model.AgentToolResult;
import org.springframework.ai.tool.annotation.Tool;
import org.springframework.ai.tool.annotation.ToolParam;
import org.springframework.stereotype.Component;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

@Component
public class KnowledgeSearchTool {

    private final InspectionKnowledgeAppService knowledgeService;

    public KnowledgeSearchTool(InspectionKnowledgeAppService knowledgeService) {
        this.knowledgeService = knowledgeService;
    }

    @Tool(name = "knowledge.search", description = "检索知识库并返回最相关内容")
    public AgentToolResult search(
            @ToolParam(description = "用户问题", required = false) String question,
            @ToolParam(description = "返回条数，默认 5", required = false) Integer topK
    ) {
        List<String> docs = knowledgeService.searchKnowledge(question, topK);
        Map<String, Object> data = new HashMap<>();
        data.put("question", question);
        data.put("topK", topK);
        data.put("matches", docs);
        data.put("source", "local");

        AgentToolResult result = new AgentToolResult();
        result.setToolName("knowledge.search");
        result.setSuccess(true);
        result.setMessage("知识库检索完成");
        result.setData(data);
        return result;
    }
}
