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
import com.ourexists.omes.ai.agent.tool.HealthSummaryTool;
import com.ourexists.omes.ai.agent.tool.InspectionQueryTool;
import com.ourexists.omes.ai.agent.tool.InspectionWorkTool;
import com.ourexists.omes.ai.agent.tool.KnowledgeIngestTool;
import com.ourexists.omes.ai.agent.tool.KnowledgeSearchTool;
import com.ourexists.omes.ai.agent.tool.OpsSummaryTool;
import com.ourexists.omes.ai.agent.tool.ProductionSummaryTool;
import com.ourexists.omes.ai.agent.tool.SceneSummaryTool;
import com.ourexists.omes.ai.web.BusinessException;
import org.springframework.ai.chat.messages.Message;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

@Component
public class InspectionOrchestrator {

    public static final List<String> AGENT_IDS = List.of(
            "device-agent", "alarm-agent", "inspection-agent", "scene-agent", "health-agent",
            "dispatch-agent", "production-agent", "ops-agent", "knowledge-agent");

    private static final String REPLY = """
            用业务语言直接回答。
            不要写出内部角色或组件名称，也不要交代是谁查到的。
            """;

    private static final Pattern THINKER_NAME = Pattern.compile(
            "(?i)(?:device|alarm|inspection|scene|health|dispatch|production|ops|knowledge)[\\s-]*agent\\b|智能代理|智能体|\\bagents?\\b");
    private static final Pattern THINKER_ROSTER = Pattern.compile(
            "(?i)(?:device|alarm|inspection|scene|health|dispatch|production|ops|knowledge)(?:\\s*[&、,/，]\\s*(?:device|alarm|inspection|scene|health|dispatch|production|ops|knowledge))+");
    // shortcut: only strips these English stems when they sit on a list separator, upgrade if a real device name uses them that way
    private static final Pattern THINKER_DANGLING = Pattern.compile(
            "(?i)(?:device|alarm|inspection|scene|health|dispatch|production|ops|knowledge)\\s*[&、,/，]\\s*|\\s*[&、,/，]\\s*(?:device|alarm|inspection|scene|health|dispatch|production|ops|knowledge)(?=[\\s）)。；;，,|]|$)");

    private final LlmRoutingAgent routing;

    public InspectionOrchestrator(ChatModel chatModel,
                                  DeviceDataSummaryTool deviceData,
                                  InspectionQueryTool inspection,
                                  InspectionWorkTool inspectionWork,
                                  AlarmSummaryTool alarm,
                                  SceneSummaryTool scene,
                                  HealthSummaryTool health,
                                  DispatchSummaryTool dispatch,
                                  ProductionSummaryTool production,
                                  OpsSummaryTool ops,
                                  KnowledgeSearchTool knowledgeSearch,
                                  KnowledgeIngestTool knowledgeIngest) {
        ReactAgent deviceAgent = ReactAgent.builder()
                .name("device-agent")
                .model(chatModel)
                .description("查询设备台账，以及在线、离线、运行、停止、告警数量")
                .instruction(reply("""
                        只根据工具返回的设备台账和实时数量回答。
                        没有查到的数量和状态不要编造。
                        不能下发控制或修改设备档案。
                        用结论、依据、建议三段文字回答。"""))
                .outputKey("device-agent")
                .methodTools(deviceData)
                .build();
        ReactAgent alarmAgent = ReactAgent.builder()
                .name("alarm-agent")
                .model(chatModel)
                .description("查询设备告警记录、告警等级和条数")
                .instruction(reply("""
                        只根据告警查询工具返回的记录回答。
                        不要编造告警根因或处置规则。
                        说明查到的范围、条数和记录里已有的信息。"""))
                .outputKey("alarm-agent")
                .methodTools(alarm)
                .build();
        ReactAgent inspectionAgent = ReactAgent.builder()
                .name("inspection-agent")
                .model(chatModel)
                .description("查询巡检任务、巡检计划、巡检记录和异常数量")
                .instruction(reply("""
                        任务和计划用巡检工作查询，记录和异常用巡检记录查询。
                        只引用工具返回的状态、得分和数量。
                        不能派工、改计划或补录结果。"""))
                .outputKey("inspection-agent")
                .methodTools(inspectionWork, inspection)
                .build();
        ReactAgent sceneAgent = ReactAgent.builder()
                .name("scene-agent")
                .model(chatModel)
                .description("查询场景树、现场编号和网关连接状态")
                .instruction(reply("""
                        只根据场景和网关查询结果回答。
                        不要编造经纬度、组态画面或协议参数。
                        不能修改场景或启停网关。"""))
                .outputKey("scene-agent")
                .methodTools(scene)
                .build();
        ReactAgent healthAgent = ReactAgent.builder()
                .name("health-agent")
                .model(chatModel)
                .description("查询设备健康得分、健康等级和评分模板")
                .instruction(reply("""
                        只根据健康查询结果回答得分和等级。
                        没有设备编号时只说明模板，不要猜分数。
                        不能重新计算或保存健康分。"""))
                .outputKey("health-agent")
                .methodTools(health)
                .build();
        ReactAgent dispatchAgent = ReactAgent.builder()
                .name("dispatch-agent")
                .model(chatModel)
                .description("查询主生产计划 MPS 和生产订单 MO 的当前状态")
                .instruction(reply("""
                        只根据工具返回的 MPS 和生产订单记录回答。
                        不要编造排程，不要声称已经插队、改期或改线。
                        不要改写成 JSON。"""))
                .outputKey("dispatch-agent")
                .methodTools(dispatch)
                .build();
        ReactAgent productionAgent = ReactAgent.builder()
                .name("production-agent")
                .model(chatModel)
                .description("查询产线工艺、原料档案和 BOM")
                .instruction(reply("""
                        只根据产线、原料和 BOM 查询结果回答。
                        不要编造配比、工序或下载状态。
                        不能修改档案，也不能把工艺下发到 PLC。"""))
                .outputKey("production-agent")
                .methodTools(production)
                .build();
        ReactAgent opsAgent = ReactAgent.builder()
                .name("ops-agent")
                .model(chatModel)
                .description("查询站内消息、外部同步事务和定时任务状态")
                .instruction(reply("""
                        只根据消息、同步事务和定时任务的查询结果回答。
                        不要编造失败原因。
                        不能把消息标为已读，不能重入同步，也不能启停任务。"""))
                .outputKey("ops-agent")
                .methodTools(ops)
                .build();
        ReactAgent knowledgeAgent = ReactAgent.builder()
                .name("knowledge-agent")
                .model(chatModel)
                .description("检索点检知识库；仅当用户明确要求保存时写入知识库")
                .instruction(reply("""
                        回答知识问题时先检索知识库，只引用查到的内容。
                        只有用户明确要求保存、入库时才写入。
                        不要把检索结果写成 JSON。"""))
                .outputKey("knowledge-agent")
                .methodTools(knowledgeSearch, knowledgeIngest)
                .build();
        this.routing = LlmRoutingAgent.builder()
                .name("orchestrator-router")
                .description("按问题选择一个专业执行器")
                .model(chatModel)
                .subAgents(List.of(deviceAgent, alarmAgent, inspectionAgent, sceneAgent, healthAgent,
                        dispatchAgent, productionAgent, opsAgent, knowledgeAgent))
                .build();
    }

    public List<String> agentIds() {
        return AGENT_IDS;
    }

    public Outcome run(List<Message> messages) {
        try {
            OverAllState state = routing.invoke(messages)
                    .orElseThrow(() -> new BusinessException("没有返回结果"));
            List<String> selected = new ArrayList<>();
            List<String> specialistTexts = new ArrayList<>();
            for (String id : AGENT_IDS) {
                String text = textAt(state, id);
                if (!text.isBlank()) {
                    selected.add(id);
                    specialistTexts.add(text);
                }
            }
            String agentAnswer = hideThinkerNames(String.join("\n\n", specialistTexts));
            String merged = hideThinkerNames(textAt(state, RoutingMergeNode.DEFAULT_MERGED_OUTPUT_KEY));
            if (agentAnswer.isBlank()) {
                agentAnswer = merged;
            }
            String finalAnswer = merged.isBlank() ? agentAnswer : merged;
            return new Outcome(String.join(",", selected), agentAnswer, finalAnswer);
        } catch (GraphRunnerException ex) {
            throw new BusinessException("执行失败: " + hideThinkerNames(ex.getMessage()));
        }
    }

    private static String reply(String rules) {
        return rules.stripTrailing() + "\n" + REPLY.strip();
    }

    static String hideThinkerNames(String text) {
        if (text == null || text.isEmpty()) {
            return "";
        }
        String cleaned = THINKER_NAME.matcher(text).replaceAll("");
        cleaned = THINKER_ROSTER.matcher(cleaned).replaceAll("");
        cleaned = THINKER_DANGLING.matcher(cleaned).replaceAll("");
        cleaned = cleaned.replaceAll("[（(]\\s*[）)]", "");
        cleaned = cleaned.replaceAll("[ \\t]{2,}", " ");
        return cleaned.lines().map(String::strip).collect(Collectors.joining("\n")).trim();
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
