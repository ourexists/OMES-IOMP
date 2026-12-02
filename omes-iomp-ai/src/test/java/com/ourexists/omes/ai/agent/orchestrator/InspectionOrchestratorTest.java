package com.ourexists.omes.ai.agent.orchestrator;

import com.ourexists.omes.ai.agent.tool.AlarmSummaryTool;
import com.ourexists.omes.ai.agent.tool.DeviceDataSummaryTool;
import com.ourexists.omes.ai.agent.tool.DispatchSummaryTool;
import com.ourexists.omes.ai.agent.tool.HealthSummaryTool;
import com.ourexists.omes.ai.agent.tool.InspectionQueryTool;
import com.ourexists.omes.ai.agent.tool.InspectionWorkTool;
import com.ourexists.omes.ai.agent.tool.KnowledgeIngestTool;
import com.ourexists.omes.ai.agent.tool.KnowledgeSearchTool;
import com.ourexists.omes.ai.agent.tool.OpsSummaryTool;
import com.ourexists.omes.ai.agent.tool.ProductionSummaryTool;
import com.ourexists.omes.ai.agent.tool.SceneSummaryTool;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.model.ChatModel;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.Mockito.mock;

class InspectionOrchestratorTest {

    @Test
    void buildsRoutingAgentFromBuilders() {
        ChatModel model = mock(ChatModel.class);
        InspectionOrchestrator orchestrator = new InspectionOrchestrator(
                model,
                new DeviceDataSummaryTool(null),
                new InspectionQueryTool(null),
                new InspectionWorkTool(null),
                new AlarmSummaryTool(null),
                new SceneSummaryTool(null),
                new HealthSummaryTool(null),
                new DispatchSummaryTool(null),
                new ProductionSummaryTool(null),
                new OpsSummaryTool(null),
                new KnowledgeSearchTool(null),
                new KnowledgeIngestTool(null));
        assertEquals(List.of(
                "device-agent", "alarm-agent", "inspection-agent", "scene-agent", "health-agent",
                "dispatch-agent", "production-agent", "ops-agent", "knowledge-agent"), orchestrator.agentIds());
    }

    @Test
    void hidesThinkerNamesInTheReply() {
        String leaked = """
                所有智能代理（Alarm、Scene、Health）均无法通过工具获取有效数据。
                Alarm & Health-agent 明确报错 `invalid internal service key`
                Scene-agent 指出无法获取最新状态及点检记录
                所有 Agent 均报告无法返回具体统计或评分数据
                """;
        String cleaned = InspectionOrchestrator.hideThinkerNames(leaked);
        assertEquals("""
                所有均无法通过工具获取有效数据。
                明确报错 `invalid internal service key`
                指出无法获取最新状态及点检记录
                所有 均报告无法返回具体统计或评分数据""", cleaned);
    }
}
