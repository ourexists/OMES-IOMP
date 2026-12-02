package com.ourexists.omes.ai.knowledge.controller;

import com.ourexists.omes.ai.web.ApiResponse;
import com.ourexists.omes.ai.web.BusinessException;
import com.ourexists.omes.ai.knowledge.service.InspectionKnowledgeAppService;
import com.ourexists.omes.ai.knowledge.service.KnowledgeFileText;
import com.ourexists.omes.ai.knowledge.model.KnowledgeAnswer;
import com.ourexists.omes.ai.knowledge.model.KnowledgeAskRequest;
import com.ourexists.omes.ai.knowledge.model.KnowledgeIngestRequest;
import com.ourexists.omes.ai.knowledge.model.KnowledgeReindexRequest;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.util.HashMap;
import java.util.Map;

@Tag(name = "AI巡检报告-知识库子模块")
@RestController
@RequestMapping("/inspection/ai/knowledge")
public class InspectionKnowledgeController {

    private final InspectionKnowledgeAppService knowledgeService;

    public InspectionKnowledgeController(InspectionKnowledgeAppService knowledgeService) {
        this.knowledgeService = knowledgeService;
    }

    @Operation(summary = "同步巡检记录到知识库，只替换巡检案例")
    @PostMapping("/reindex")
    public ApiResponse<Map<String, Object>> reindex(@RequestBody(required = false) KnowledgeReindexRequest request) {
        Integer limit = request == null ? null : request.getLimit();
        int indexed = knowledgeService.rebuildKnowledgeBase(limit);
        Map<String, Object> result = new HashMap<>();
        result.put("indexed", indexed);
        result.put("provider", knowledgeService.providerSummary());
        return ApiResponse.success(result);
    }

    @Operation(summary = "知识库文档列表")
    @GetMapping("/documents")
    public ApiResponse<Map<String, Object>> documents() {
        Map<String, Object> result = new HashMap<>();
        result.put("documents", knowledgeService.listDocuments());
        result.put("provider", knowledgeService.providerSummary());
        return ApiResponse.success(result);
    }

    @Operation(summary = "删除一篇知识")
    @PostMapping("/documents/delete")
    public ApiResponse<Map<String, Object>> delete(@RequestParam("docId") String docId) {
        if (docId == null || docId.isBlank() || !knowledgeService.deleteDocument(docId)) {
            throw new BusinessException("知识不存在");
        }
        Map<String, Object> result = new HashMap<>();
        result.put("deleted", true);
        return ApiResponse.success(result);
    }

    @Operation(summary = "知识库检索问答")
    @PostMapping("/ask")
    public ApiResponse<Map<String, Object>> ask(@RequestBody KnowledgeAskRequest request) {
        if (request == null || request.getQuestion() == null || request.getQuestion().isBlank()) {
            throw new BusinessException("问题不能为空");
        }
        KnowledgeAnswer answer = knowledgeService.askKnowledge(request.getQuestion(), request.getTopK());
        Map<String, Object> result = new HashMap<>();
        result.put("answer", answer.getAnswer());
        result.put("references", answer.getReferences());
        return ApiResponse.success(result);
    }

    @Operation(summary = "从上传文件抽出正文，确认后再入库")
    @PostMapping(value = "/extract", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ApiResponse<Map<String, Object>> extract(@RequestParam("file") MultipartFile file) {
        if (file == null || file.isEmpty()) {
            throw new BusinessException("请选择文件");
        }
        String filename = file.getOriginalFilename();
        final byte[] bytes;
        try {
            bytes = file.getBytes();
        } catch (IOException ex) {
            throw new BusinessException("文件无法读取，请确认是 txt、md 或 docx");
        }
        Map<String, Object> result = new HashMap<>();
        result.put("text", KnowledgeFileText.read(filename, bytes));
        result.put("title", KnowledgeFileText.titleOf(filename));
        return ApiResponse.success(result);
    }

    @Operation(summary = "知识库上传入库（结构化/非结构化）")
    @PostMapping("/ingest")
    public ApiResponse<Map<String, Object>> ingest(@RequestBody KnowledgeIngestRequest request) {
        int docs = knowledgeService.ingestKnowledge(request);
        Map<String, Object> result = new HashMap<>();
        result.put("ingested", docs);
        result.put("provider", knowledgeService.providerSummary());
        return ApiResponse.success(result);
    }
}
