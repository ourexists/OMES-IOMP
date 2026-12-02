package com.ourexists.omes.ai.agent.chat.service;

import com.ourexists.omes.ai.agent.orchestrator.InspectionOrchestrator;
import com.ourexists.omes.ai.web.BusinessException;
import com.ourexists.omes.ai.web.CurrentOperator;
import com.ourexists.omes.ai.agent.chat.store.AgentSessionStore;
import com.ourexists.omes.ai.config.AgentProperties;
import com.ourexists.omes.ai.agent.model.AgentChatConfigResponse;
import com.ourexists.omes.ai.agent.model.AgentChatNodeReply;
import com.ourexists.omes.ai.agent.model.AgentChatRequest;
import com.ourexists.omes.ai.agent.model.AgentChatResponse;
import com.ourexists.omes.ai.agent.model.AgentMessageDto;
import com.ourexists.omes.ai.agent.model.AgentSessionDto;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.messages.Message;
import org.springframework.ai.chat.messages.UserMessage;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

@Service
public class AgentOrchestrationChatService {

    private final AgentProperties properties;
    private final AgentSessionStore sessionStore;
    private final InspectionOrchestrator orchestrator;

    public AgentOrchestrationChatService(AgentProperties properties,
                                         AgentSessionStore sessionStore,
                                         InspectionOrchestrator orchestrator) {
        this.properties = properties;
        this.sessionStore = sessionStore;
        this.orchestrator = orchestrator;
    }

    public AgentChatResponse chat(AgentChatRequest request) {
        Turn turn = startTurn(request);
        return finishTurn(turn, turn.finalAnswer);
    }

    public void streamChat(AgentChatRequest request, ChatStreamSink sink) throws Exception {
        Turn turn = startTurn(request);
        sink.onSession(turn.sessionId);
        if (turn.nodeReply != null) {
            sink.onNodeReply(turn.nodeReply);
        }
        if (turn.finalAnswer != null && !turn.finalAnswer.isBlank()) {
            sink.onDelta(turn.finalAnswer);
        }
        sink.onComplete(finishTurn(turn, turn.finalAnswer));
    }

    public AgentChatConfigResponse config() {
        AgentChatConfigResponse response = new AgentChatConfigResponse();
        response.setMaxHistory(Math.max(1, properties.getMultiAgent().getMaxHistory()));
        int window = properties.getMultiAgent().getMemoryWindowMessages();
        if (window <= 0) {
            window = Math.max(1, properties.getMultiAgent().getMaxHistory());
        }
        response.setMemoryWindowMessages(window);
        response.setShortTermTtlMinutes(Math.max(1, properties.getSession().getShortTermTtlMinutes()));
        response.setMaxMessageLength(Math.max(100, properties.getMultiAgent().getMaxMessageLength()));
        response.setEnabledAgents(orchestrator.agentIds());
        return response;
    }

    public String createSession(String title) {
        String actualTitle = (title == null || title.isBlank()) ? "新对话" : title.trim();
        String actualOperator = resolveCurrentOperator();
        String sessionId = sessionStore.createSession(actualTitle, actualOperator);
        sessionStore.saveAudit(sessionId, actualOperator, "create-session", true, actualTitle);
        return sessionId;
    }

    public List<AgentSessionDto> sessions() {
        return sessionStore.listSessions(resolveCurrentOperator());
    }

    public List<AgentMessageDto> messages(String sessionId) {
        if (sessionId == null || sessionId.isBlank()) {
            return Collections.emptyList();
        }
        AgentSessionDto session = sessionStore.getSession(sessionId);
        if (session == null || !sameOperator(session.getOperatorId(), resolveCurrentOperator())) {
            return Collections.emptyList();
        }
        return sessionStore.listMessages(sessionId);
    }

    public boolean deleteSession(String sessionId) {
        if (sessionId == null || sessionId.isBlank()) {
            return false;
        }
        String operator = resolveCurrentOperator();
        AgentSessionDto session = sessionStore.getSession(sessionId);
        if (session == null || !sameOperator(session.getOperatorId(), operator)) {
            return false;
        }
        boolean deleted = sessionStore.deleteSession(sessionId);
        sessionStore.saveAudit(sessionId, operator, "delete-session", deleted, deleted ? "ok" : "session not found");
        return deleted;
    }

    private String ensureSession(String sessionId, String operator) {
        if (sessionId != null && !sessionId.isBlank()) {
            return sessionId;
        }
        return createSession("新对话");
    }

    private void autoTitleSessionIfNeeded(String sessionId, String userMessage, String operator) {
        if (sessionId == null || sessionId.isBlank() || userMessage == null || userMessage.isBlank()) {
            return;
        }
        AgentSessionDto session = sessionStore.getSession(sessionId);
        if (session == null) {
            return;
        }
        String title = session.getTitle() == null ? "" : session.getTitle().trim();
        if (!title.isEmpty() && !"新对话".equals(title) && !"AI Multi-Agent Session".equals(title)) {
            return;
        }
        List<AgentMessageDto> existing = sessionStore.listMessages(sessionId);
        if (existing != null && !existing.isEmpty()) {
            return;
        }
        String generatedTitle = buildChatLikeTitle(userMessage);
        if (generatedTitle.isEmpty()) {
            return;
        }
        boolean updated = sessionStore.updateSessionTitle(sessionId, generatedTitle);
        if (updated) {
            sessionStore.saveAudit(sessionId, operator, "rename-session", true, generatedTitle);
        }
    }

    private String buildChatLikeTitle(String userMessage) {
        String normalized = userMessage.replaceAll("\\s+", " ").trim();
        if (normalized.isEmpty()) {
            return "";
        }
        int maxChars = 24;
        if (normalized.length() <= maxChars) {
            return normalized;
        }
        return normalized.substring(0, maxChars) + "...";
    }

    private String resolveCurrentOperator() {
        return CurrentOperator.id();
    }

    private Turn startTurn(AgentChatRequest request) {
        if (request == null) {
            throw new BusinessException("请求体不能为空");
        }
        String message = request.getMessage() == null ? "" : request.getMessage().trim();
        if (message.isEmpty()) {
            throw new BusinessException("消息不能为空");
        }
        int maxMessageLength = Math.max(100, properties.getMultiAgent().getMaxMessageLength());
        if (message.length() > maxMessageLength) {
            throw new BusinessException("消息长度超限，最大允许 " + maxMessageLength + " 字符");
        }
        String operator = resolveCurrentOperator();
        assertOwnsSession(request.getSessionId(), operator);
        String sessionId = ensureSession(request.getSessionId(), operator);
        autoTitleSessionIfNeeded(sessionId, message, operator);

        List<Message> history = recentMessages(sessionId);
        history.add(new UserMessage(message));
        InspectionOrchestrator.Outcome outcome = orchestrator.run(history);
        AgentChatNodeReply routed = new AgentChatNodeReply();
        routed.setAgentName(outcome.selectedAgentId());
        routed.setRole(roleOf(outcome.selectedAgentId()));
        routed.setContent(outcome.agentAnswer());
        Turn turn = new Turn();
        turn.operator = operator;
        turn.sessionId = sessionId;
        turn.message = message;
        turn.selectedAgentId = outcome.selectedAgentId();
        turn.agentAnswer = outcome.agentAnswer();
        turn.finalAnswer = outcome.finalAnswer();
        turn.nodeReply = routed;
        return turn;
    }

    private List<Message> recentMessages(String sessionId) {
        List<AgentMessageDto> rows = sessionStore.listMessages(sessionId);
        if (rows == null || rows.isEmpty()) {
            return new ArrayList<>();
        }
        List<Message> matched = new ArrayList<>();
        for (AgentMessageDto row : rows) {
            if (row == null || row.getContent() == null || row.getContent().isBlank() || row.getRole() == null) {
                continue;
            }
            String role = row.getRole().trim();
            if ("user".equalsIgnoreCase(role)) {
                matched.add(new UserMessage(row.getContent().trim()));
            } else if ("assistant-final".equalsIgnoreCase(role)) {
                matched.add(new AssistantMessage(row.getContent().trim()));
            }
        }
        int window = properties.getMultiAgent().getMemoryWindowMessages();
        if (window <= 0) {
            window = Math.max(1, properties.getMultiAgent().getMaxHistory());
        }
        if (matched.size() <= window) {
            return matched;
        }
        return new ArrayList<>(matched.subList(matched.size() - window, matched.size()));
    }

    private static String roleOf(String agentId) {
        if (agentId == null || agentId.isBlank()) {
            return "assistant";
        }
        String first = agentId.split(",")[0];
        return first.endsWith("-agent") ? first.substring(0, first.length() - "-agent".length()) : first;
    }

    private AgentChatResponse finishTurn(Turn turn, String finalAnswer) {
        AgentChatResponse response = new AgentChatResponse();
        response.setNodeReplies(List.of(turn.nodeReply));
        response.setFinalAnswer(finalAnswer);
        response.setUsedAgents(turn.selectedAgentId == null || turn.selectedAgentId.isBlank()
                ? List.of()
                : List.of(turn.selectedAgentId.split(",")));
        response.setSessionId(turn.sessionId);
        sessionStore.appendMessage(turn.sessionId, "user", turn.message);
        sessionStore.appendMessage(turn.sessionId, turn.nodeReply.getAgentName(), turn.nodeReply.getContent());
        sessionStore.appendMessage(turn.sessionId, "assistant-final", finalAnswer);
        sessionStore.saveAudit(turn.sessionId, turn.operator, "multi-chat", true, "used agents: " + turn.selectedAgentId);
        return response;
    }

    private void assertOwnsSession(String sessionId, String operator) {
        if (sessionId == null || sessionId.isBlank()) {
            return;
        }
        AgentSessionDto session = sessionStore.getSession(sessionId);
        if (session == null) {
            return;
        }
        if (!sameOperator(session.getOperatorId(), operator)) {
            throw new BusinessException("无权访问该会话");
        }
    }

    private boolean sameOperator(String stored, String current) {
        return normalizeOperator(stored).equals(normalizeOperator(current));
    }

    private String normalizeOperator(String operatorId) {
        if (operatorId == null || operatorId.isBlank()) {
            return "anonymous";
        }
        return operatorId.trim();
    }

    public interface ChatStreamSink {
        void onSession(String sessionId) throws Exception;

        void onNodeReply(AgentChatNodeReply reply) throws Exception;

        void onDelta(String delta) throws Exception;

        void onComplete(AgentChatResponse response) throws Exception;
    }

    private static final class Turn {
        private String operator;
        private String sessionId;
        private String message;
        private String selectedAgentId;
        private String agentAnswer;
        private AgentChatNodeReply nodeReply;
        private String finalAnswer;
    }

}
