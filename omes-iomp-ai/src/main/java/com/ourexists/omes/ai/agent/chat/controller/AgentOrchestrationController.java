package com.ourexists.omes.ai.agent.chat.controller;

import com.ourexists.omes.ai.web.ApiResponse;
import com.ourexists.omes.ai.agent.chat.service.AgentOrchestrationChatService;
import com.ourexists.omes.ai.agent.model.*;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.context.request.RequestAttributes;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;

@Tag(name = "AI巡检报告-Agent工具编排")
@RestController
@RequestMapping("/inspection/ai/agent")
public class AgentOrchestrationController {

    private final AgentOrchestrationChatService agentOrchestrationChatService;

    public AgentOrchestrationController(AgentOrchestrationChatService agentOrchestrationChatService) {
        this.agentOrchestrationChatService = agentOrchestrationChatService;
    }

    @Operation(summary = "多Agent对话（含自定义子Agent）")
    @PostMapping("/multi-chat")
    public ApiResponse<AgentChatResponse> multiChat(@RequestBody AgentChatRequest request) {
        return ApiResponse.success(agentOrchestrationChatService.chat(request));
    }

    @Operation(summary = "多Agent对话流式输出（SSE）")
    @PostMapping(value = "/multi-chat/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter multiChatStream(@RequestBody AgentChatRequest request) {
        SseEmitter emitter = new SseEmitter(120_000L);
        RequestAttributes requestAttributes = RequestContextHolder.getRequestAttributes();
        CompletableFuture.runAsync(() -> {
            if (requestAttributes != null) {
                RequestContextHolder.setRequestAttributes(requestAttributes);
            }
            try {
                agentOrchestrationChatService.streamChat(request, new AgentOrchestrationChatService.ChatStreamSink() {
                    @Override
                    public void onSession(String sessionId) throws Exception {
                        emitter.send(SseEmitter.event().name("session").data(Map.of("sessionId", sessionId)));
                    }

                    @Override
                    public void onNodeReply(AgentChatNodeReply reply) throws Exception {
                        emitter.send(SseEmitter.event().name("node_reply").data(reply));
                    }

                    @Override
                    public void onDelta(String delta) throws Exception {
                        emitter.send(SseEmitter.event().name("delta").data(Map.of("delta", delta == null ? "" : delta)));
                    }

                    @Override
                    public void onComplete(AgentChatResponse response) throws Exception {
                        String finalAnswer = response.getFinalAnswer() == null ? "" : response.getFinalAnswer();
                        emitter.send(SseEmitter.event().name("final").data(Map.of("finalAnswer", finalAnswer)));
                        emitter.send(SseEmitter.event().name("done").data(Map.of("ok", true)));
                    }
                });
                emitter.complete();
            } catch (Exception ex) {
                try {
                    emitter.send(SseEmitter.event().name("error").data(Map.of("message", ex.getMessage())));
                } catch (Exception ignored) {
                }
                emitter.completeWithError(ex);
            } finally {
                RequestContextHolder.resetRequestAttributes();
            }
        });
        return emitter;
    }

    @Operation(summary = "获取多Agent产品化配置")
    @GetMapping("/multi-chat/config")
    public ApiResponse<AgentChatConfigResponse> multiChatConfig() {
        return ApiResponse.success(agentOrchestrationChatService.config());
    }

    @Operation(summary = "创建多Agent会话")
    @PostMapping("/multi-chat/session/create")
    public ApiResponse<Map<String, String>> createSession(@RequestBody(required = false) AgentSessionCreateRequest request) {
        String title = request == null ? null : request.getTitle();
        String sessionId = agentOrchestrationChatService.createSession(title);
        return ApiResponse.success(Map.of("sessionId", sessionId));
    }

    @Operation(summary = "查询多Agent会话列表")
    @GetMapping("/multi-chat/session/list")
    public ApiResponse<List<AgentSessionDto>> sessions() {
        return ApiResponse.success(agentOrchestrationChatService.sessions());
    }

    @Operation(summary = "查询会话消息列表")
    @GetMapping("/multi-chat/session/messages")
    public ApiResponse<List<AgentMessageDto>> messages(@RequestParam String sessionId) {
        return ApiResponse.success(agentOrchestrationChatService.messages(sessionId));
    }

    @Operation(summary = "删除会话")
    @PostMapping("/multi-chat/session/delete")
    public ApiResponse<Map<String, Object>> deleteSession(@RequestParam String sessionId) {
        boolean deleted = agentOrchestrationChatService.deleteSession(sessionId);
        return ApiResponse.success(Map.of("deleted", deleted, "sessionId", sessionId));
    }
}
