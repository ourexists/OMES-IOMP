package com.ourexists.omes.ai.knowledge.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.ourexists.omes.ai.web.BusinessException;
import com.ourexists.omes.ai.config.AgentProperties;
import com.ourexists.omes.ai.knowledge.model.InspectionReportRequest;
import com.ourexists.omes.ai.knowledge.model.KnowledgeAnswer;
import com.ourexists.omes.ai.knowledge.model.KnowledgeDocument;
import com.ourexists.omes.ai.knowledge.model.KnowledgeHit;
import com.ourexists.omes.ai.knowledge.model.KnowledgeIngestRequest;
import com.ourexists.omes.ai.knowledge.model.InspectRecordDto;
import com.ourexists.omes.ai.knowledge.model.InspectRecordItemDto;
import com.ourexists.omes.ai.shared.service.InspectionRecordQueryService;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.*;

@Service
public class InspectionKnowledgeAppService {

    private static final DateTimeFormatter TIME_FORMATTER = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");

    private final AgentProperties properties;
    private final InspectionRecordQueryService recordQueryService;
    private final InspectionKnowledgeService knowledgeStoreService;
    private final ChatModel chatModel;
    private final ObjectMapper objectMapper = new ObjectMapper();

    public InspectionKnowledgeAppService(AgentProperties properties,
                                         InspectionRecordQueryService recordQueryService,
                                         InspectionKnowledgeService knowledgeStoreService,
                                         ChatModel chatModel) {
        this.properties = properties;
        this.recordQueryService = recordQueryService;
        this.knowledgeStoreService = knowledgeStoreService;
        this.chatModel = chatModel;
    }

    public int rebuildKnowledgeBase(Integer limit) {
        int actualLimit = limit == null || limit <= 0 ? 50 : limit;
        InspectionReportRequest request = new InspectionReportRequest();
        request.setLimit(actualLimit);
        request.setDays(7);
        request.setIncludeOnlyAbnormal(false);
        List<InspectRecordDto> records = recordQueryService.listRecords(request);
        knowledgeStoreService.clearInspectionKnowledge();
        if (records == null || records.isEmpty()) {
            return 0;
        }
        int indexed = 0;
        for (InspectRecordDto record : records) {
            if (record == null) {
                continue;
            }
            String text = toRecordText(record);
            if (text.isBlank()) {
                continue;
            }
            knowledgeStoreService.addDocument(recordTitle(record), "inspection", "inspection", List.of(text));
            indexed++;
        }
        return indexed;
    }

    public int ingestKnowledge(KnowledgeIngestRequest request) {
        List<String> docs = toKnowledgeDocuments(request);
        if (docs.isEmpty()) {
            throw new BusinessException("没有可入库的内容");
        }
        knowledgeStoreService.addDocument(documentTitle(request, docs.get(0)), categoryOf(request), "manual", docs);
        return docs.size();
    }

    public List<KnowledgeDocument> listDocuments() {
        return knowledgeStoreService.listDocuments();
    }

    public boolean deleteDocument(String docId) {
        return knowledgeStoreService.deleteDocument(docId);
    }

    public KnowledgeAnswer askKnowledge(String question, Integer topK) {
        int actualTopK = topK == null || topK <= 0 ? properties.getTopK() : topK;
        List<KnowledgeHit> hits = knowledgeStoreService.searchHits(question, actualTopK);
        KnowledgeAnswer result = new KnowledgeAnswer();
        result.setReferences(hits);
        if (hits.isEmpty()) {
            result.setAnswer("知识库暂无可匹配内容。可以先写入资料，或从巡检记录同步。");
            return result;
        }
        StringBuilder context = new StringBuilder();
        int index = 1;
        for (KnowledgeHit hit : hits) {
            context.append('[').append(index++).append("] ");
            if (hit.getTitle() != null && !hit.getTitle().isBlank()) {
                context.append(hit.getTitle()).append('\n');
            }
            context.append(hit.getText() == null ? "" : hit.getText()).append("\n---\n");
        }
        String prompt = "你是制造业设备点检与运维专家。只根据下面的知识片段回答，步骤要能在现场执行。知识不够时直接说明，不要编造案例。\n\n问题："
                + question + "\n\n知识片段：\n" + context;
        try {
            ChatResponse response = chatModel.call(new Prompt(prompt));
            if (response == null || response.getResult() == null || response.getResult().getOutput() == null) {
                result.setAnswer("");
                return result;
            }
            String text = response.getResult().getOutput().getText();
            result.setAnswer(text == null ? "" : text);
            return result;
        } catch (Exception ex) {
            result.setAnswer("模型暂不可用，请先查看命中的知识片段。");
            return result;
        }
    }

    public List<String> searchKnowledge(String question, Integer topK) {
        int actualTopK = topK == null || topK <= 0 ? properties.getTopK() : topK;
        return knowledgeStoreService.searchKnowledge(question, actualTopK);
    }

    private String toRecordText(InspectRecordDto record) {
        StringBuilder text = new StringBuilder();
        text.append("设备: ").append(recordTitle(record)).append('\n')
                .append("巡检时间: ").append(formatTime(record.getRecordTime())).append('\n')
                .append("分值: ").append(record.getScore() == null ? "-" : record.getScore()).append('\n');
        if (record.getItems() != null) {
            for (InspectRecordItemDto item : record.getItems()) {
                if (item == null) {
                    continue;
                }
                text.append("- 项目: ").append(item.getItemName())
                        .append(", 结果: ").append(item.getResultDesc())
                        .append(", 备注: ").append(item.getRemark())
                        .append('\n');
            }
        }
        return text.toString();
    }

    private String recordTitle(InspectRecordDto record) {
        String name = record.getEquipName() == null ? "" : record.getEquipName().trim();
        String code = record.getEquipSelfCode() == null ? "" : record.getEquipSelfCode().trim();
        String title;
        if (!name.isEmpty() && !code.isEmpty()) {
            title = name + " " + code;
        } else if (!name.isEmpty()) {
            title = name;
        } else if (!code.isEmpty()) {
            title = code;
        } else {
            title = "巡检记录";
        }
        return title.length() > 80 ? title.substring(0, 80) : title;
    }

    private String documentTitle(KnowledgeIngestRequest request, String firstChunk) {
        if (request != null && request.getSourceName() != null && !request.getSourceName().isBlank()) {
            String title = request.getSourceName().trim();
            return title.length() > 80 ? title.substring(0, 80) : title;
        }
        String line = firstLine(firstChunk);
        if (line.isEmpty()) {
            return "未命名资料";
        }
        return line.length() > 40 ? line.substring(0, 40) : line;
    }

    private String categoryOf(KnowledgeIngestRequest request) {
        if (request == null || request.getCategory() == null || request.getCategory().isBlank()) {
            return "guide";
        }
        String category = request.getCategory().trim().toLowerCase();
        if ("fault".equals(category) || "standard".equals(category) || "guide".equals(category)
                || "asset".equals(category) || "inspection".equals(category)) {
            return category;
        }
        return "guide";
    }

    private String firstLine(String text) {
        if (text == null) {
            return "";
        }
        for (String line : text.split("\n")) {
            String trimmed = line.trim();
            if (trimmed.isEmpty() || trimmed.startsWith("来源:") || trimmed.startsWith("段落序号:")) {
                continue;
            }
            return trimmed;
        }
        return "";
    }

    public String providerSummary() {
        return knowledgeStoreService.getProviderSummary();
    }

    private List<String> toKnowledgeDocuments(KnowledgeIngestRequest request) {
        if (request == null) {
            return Collections.emptyList();
        }
        String knowledgeType = request.getKnowledgeType() == null ? "unstructured" : request.getKnowledgeType().trim().toLowerCase();
        if ("structured".equals(knowledgeType)) {
            return buildStructuredDocuments(request.getSourceName(), request.getStructuredContent());
        }
        return buildUnstructuredDocuments(request.getSourceName(), request.getTextContent());
    }

    private List<String> buildStructuredDocuments(String sourceName, String structuredContent) {
        if (structuredContent == null || structuredContent.isBlank()) {
            return Collections.emptyList();
        }
        try {
            List<Map<String, Object>> rows;
            if (structuredContent.trim().startsWith("[")) {
                rows = objectMapper.readValue(structuredContent, new TypeReference<List<Map<String, Object>>>() {
                });
            } else {
                Map<String, Object> one = objectMapper.readValue(structuredContent, new TypeReference<Map<String, Object>>() {
                });
                rows = List.of(one);
            }
            List<String> docs = new ArrayList<>();
            for (Map<String, Object> row : rows) {
                StringBuilder text = new StringBuilder();
                text.append("来源: ").append(sourceName == null ? "structured" : sourceName).append('\n');
                for (Map.Entry<String, Object> entry : row.entrySet()) {
                    text.append(entry.getKey()).append(": ").append(entry.getValue()).append('\n');
                }
                docs.add(text.toString());
            }
            return docs;
        } catch (Exception ex) {
            throw new BusinessException("结构化知识解析失败，请确认是合法JSON对象或JSON数组");
        }
    }

    private List<String> buildUnstructuredDocuments(String sourceName, String textContent) {
        if (textContent == null || textContent.isBlank()) {
            return Collections.emptyList();
        }
        String[] chunks = textContent.split("\\n\\s*\\n");
        List<String> docs = new ArrayList<>();
        int idx = 1;
        for (String chunk : chunks) {
            String content = chunk == null ? "" : chunk.trim();
            if (content.isEmpty()) {
                continue;
            }
            String text = "来源: " + (sourceName == null ? "unstructured" : sourceName) + "\n段落序号: " + idx + "\n" + content;
            docs.add(text);
            idx++;
        }
        return docs;
    }

    private String formatTime(Date date) {
        if (date == null) {
            return "-";
        }
        LocalDateTime localDateTime = LocalDateTime.ofInstant(date.toInstant(), ZoneId.systemDefault());
        return TIME_FORMATTER.format(localDateTime);
    }
}
