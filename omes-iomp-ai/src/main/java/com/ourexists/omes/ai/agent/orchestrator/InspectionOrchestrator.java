package com.ourexists.omes.ai.agent.orchestrator;

import com.alibaba.cloud.ai.graph.GraphResponse;
import com.alibaba.cloud.ai.graph.OverAllState;
import com.alibaba.cloud.ai.graph.agent.ReactAgent;
import com.alibaba.cloud.ai.graph.agent.flow.agent.LlmRoutingAgent;
import com.alibaba.cloud.ai.graph.agent.flow.node.RoutingMergeNode;
import com.alibaba.cloud.ai.graph.exception.GraphRunnerException;
import com.ourexists.omes.ai.agent.tool.AlarmSummaryTool;
import com.ourexists.omes.ai.agent.tool.DeviceDataSummaryTool;
import com.ourexists.omes.ai.agent.tool.DispatchSummaryTool;
import com.ourexists.omes.ai.agent.tool.InspectionQueryTool;
import com.ourexists.omes.ai.agent.tool.KnowledgeIngestTool;
import com.ourexists.omes.ai.agent.tool.KnowledgeSearchTool;
import com.ourexists.omes.ai.web.BusinessException;
import org.springframework.ai.chat.messages.Message;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

@Component
public class InspectionOrchestrator {

    public static final List<String> AGENT_IDS = List.of(
            "device-agent", "alarm-agent", "dispatch-agent", "knowledge-agent");

    private final LlmRoutingAgent routing;

    public InspectionOrchestrator(ChatModel chatModel,
                                  DeviceDataSummaryTool deviceData,
                                  InspectionQueryTool inspection,
                                  AlarmSummaryTool alarm,
                                  DispatchSummaryTool dispatch,
                                  KnowledgeSearchTool knowledgeSearch,
                                  KnowledgeIngestTool knowledgeIngest) {
        ReactAgent deviceAgent = ReactAgent.builder()
                .name("device-agent")
                .model(chatModel)
                .description("查询设备台账、在线状态、点检记录和这些数据的汇总")
                .instruction("""
                        只根据工具返回的设备台账、在线状态和点检记录回答。
                        没有查到的数量、异常和原因不要编造。
                        用结论、依据、建议三段文字回答。""")
                .outputKey("device-agent")
                .methodTools(deviceData, inspection)
                .build();
        ReactAgent alarmAgent = ReactAgent.builder()
                .name("alarm-agent")
                .model(chatModel)
                .description("查询设备告警记录和告警条数")
                .instruction("""
                        只根据告警查询工具返回的记录回答。
                        不要编造告警根因、等级或处置规则。
                        说明查到的告警范围、条数和记录里已有的信息。""")
                .outputKey("alarm-agent")
                .methodTools(alarm)
                .build();
        ReactAgent dispatchAgent = ReactAgent.builder()
                .name("dispatch-agent")
                .model(chatModel)
                .description("查询生产调度、MPS 和 MO 的汇总")
                .instruction("""
                        只根据调度汇总工具返回的 MPS、MO 规模和建议回答。
                        不要编造排程结果，不要改写成 JSON。""")
                .outputKey("dispatch-agent")
                .methodTools(dispatch)
                .build();
        ReactAgent knowledgeAgent = ReactAgent.builder()
                .name("knowledge-agent")
                .model(chatModel)
                .description("检索点检知识库；仅当用户明确要求保存时写入知识库")
                .instruction("""
                        回答知识问题时先检索知识库，只引用查到的内容。
                        只有用户明确要求保存、入库时才写入。
                        不要把检索结果写成 JSON。""")
                .outputKey("knowledge-agent")
                .methodTools(knowledgeSearch, knowledgeIngest)
                .build();
        this.routing = LlmRoutingAgent.builder()
                .name("orchestrator-router")
                .description("按问题选择一个专业执行器")
                .model(chatModel)
                .subAgents(List.of(deviceAgent, alarmAgent, dispatchAgent, knowledgeAgent))
                .build();
    }

    public List<String> agentIds() {
        return AGENT_IDS;
    }

    public Outcome run(List<Message> messages) {
        try {
            OverAllState state = routing.invoke(messages)
                    .orElseThrow(() -> new BusinessException("Agent 没有返回结果"));
            List<String> selected = new ArrayList<>();
            List<String> specialistTexts = new ArrayList<>();
            for (String id : AGENT_IDS) {
                String text = textAt(state, id);
                if (!text.isBlank()) {
                    selected.add(id);
                    specialistTexts.add(text);
                }
            }
            String agentAnswer = String.join("\n\n", specialistTexts);
            String merged = textAt(state, RoutingMergeNode.DEFAULT_MERGED_OUTPUT_KEY);
            if (agentAnswer.isBlank()) {
                agentAnswer = merged;
            }
            String finalAnswer = merged.isBlank() ? agentAnswer : merged;
            return new Outcome(String.join(",", selected), agentAnswer, finalAnswer);
        } catch (GraphRunnerException ex) {
            throw new BusinessException("Agent 执行失败: " + ex.getMessage());
        }
    }

    private static String textAt(OverAllState state, String key) {
        return textOf(state.value(key).orElse(null), 0);
    }

    private static String textOf(Object value, int depth) {
        if (value == null || depth > 4) {
            return "";
        }
        if (value instanceof Message message) {
            return message.getText() == null ? "" : message.getText();
        }
        if (value instanceof GraphResponse<?> response) {
            return textOf(response.resultValue().orElse(null), depth + 1);
        }
        if (value instanceof Map<?, ?> map) {
            Object messages = map.get("messages");
            if (messages instanceof List<?> list && !list.isEmpty()) {
                return textOf(list.get(list.size() - 1), depth + 1);
            }
            return "";
        }
        if (value instanceof List<?> list && !list.isEmpty()) {
            return textOf(list.get(list.size() - 1), depth + 1);
        }
        return String.valueOf(value);
    }

    public record Outcome(String selectedAgentId, String agentAnswer, String finalAnswer) {
    }
}
