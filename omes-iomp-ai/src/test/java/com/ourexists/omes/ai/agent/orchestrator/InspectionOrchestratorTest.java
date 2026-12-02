package com.ourexists.omes.ai.agent.orchestrator;

import com.ourexists.omes.ai.agent.tool.AlarmSummaryTool;
import com.ourexists.omes.ai.agent.tool.DeviceDataSummaryTool;
import com.ourexists.omes.ai.agent.tool.DispatchSummaryTool;
import com.ourexists.omes.ai.agent.tool.InspectionQueryTool;
import com.ourexists.omes.ai.agent.tool.KnowledgeIngestTool;
import com.ourexists.omes.ai.agent.tool.KnowledgeSearchTool;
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
                new AlarmSummaryTool(null),
                new DispatchSummaryTool(null),
                new KnowledgeSearchTool(null),
                new KnowledgeIngestTool(null));
        assertEquals(List.of("device-agent", "alarm-agent", "dispatch-agent", "knowledge-agent"), orchestrator.agentIds());
    }
}
