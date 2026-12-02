package com.ourexists.omes.ai.knowledge.service;

import com.ourexists.omes.ai.config.AgentProperties;
import com.ourexists.omes.ai.knowledge.model.KnowledgeDocument;
import com.ourexists.omes.ai.knowledge.model.KnowledgeHit;
import org.springframework.ai.embedding.EmbeddingModel;
import lombok.extern.slf4j.Slf4j;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;
import org.springframework.web.client.RestClient;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

@Slf4j
@Service
public class InspectionKnowledgeService {

    private final AgentProperties properties;
    private final EmbeddingModel embeddingModel;
    private final RestClient restClient;
    private final List<String> localKnowledge = new ArrayList<>();
    private final Map<String, float[]> localVectors = new ConcurrentHashMap<>();
    private final Map<String, String> localTextById = new ConcurrentHashMap<>();
    // shortcut: document list lives in this process, same as the vector fallback; persist when the index must survive restart
    private final Map<String, StoredDocument> documents = new ConcurrentHashMap<>();
    private final Map<String, String> chunkToDoc = new ConcurrentHashMap<>();
    private volatile String activeBatchId = UUID.randomUUID().toString();

    public InspectionKnowledgeService(AgentProperties properties,
                                      EmbeddingModel embeddingModel,
                                      RestClient restClient) {
        this.properties = properties;
        this.embeddingModel = embeddingModel;
        this.restClient = restClient;
    }

    public void replaceKnowledge(List<String> docs) {
        synchronized (localKnowledge) {
            localKnowledge.clear();
            localVectors.clear();
            localTextById.clear();
            documents.clear();
            chunkToDoc.clear();
            activeBatchId = UUID.randomUUID().toString();
            if (docs != null && !docs.isEmpty()) {
                addKnowledgeLocked(docs, null);
            }
        }
        deleteStaleQdrantPoints();
    }

    public int addKnowledge(List<String> docs) {
        synchronized (localKnowledge) {
            return addKnowledgeLocked(docs, null);
        }
    }

    public KnowledgeDocument addDocument(String title, String category, String source, List<String> chunks) {
        synchronized (localKnowledge) {
            StoredDocument pending = new StoredDocument();
            pending.id = UUID.randomUUID().toString();
            pending.title = StringUtils.hasText(title) ? title.trim() : "未命名资料";
            pending.category = StringUtils.hasText(category) ? category.trim() : "guide";
            pending.source = StringUtils.hasText(source) ? source.trim() : "manual";
            pending.createdAt = System.currentTimeMillis();
            int stored = addKnowledgeLocked(chunks, pending);
            if (stored == 0) {
                return null;
            }
            documents.put(pending.id, pending);
            return pending.toView();
        }
    }

    public List<KnowledgeDocument> listDocuments() {
        synchronized (localKnowledge) {
            List<KnowledgeDocument> list = new ArrayList<>(documents.size());
            for (StoredDocument document : documents.values()) {
                list.add(document.toView());
            }
            list.sort(Comparator.comparingLong(KnowledgeDocument::getCreatedAt).reversed());
            return list;
        }
    }

    public boolean deleteDocument(String docId) {
        if (!StringUtils.hasText(docId)) {
            return false;
        }
        synchronized (localKnowledge) {
            if (!removeDocumentLocked(docId)) {
                return false;
            }
        }
        deleteQdrant(matchFilter("must", "docId", docId));
        return true;
    }

    public void clearInspectionKnowledge() {
        synchronized (localKnowledge) {
            List<String> ids = new ArrayList<>();
            for (StoredDocument document : documents.values()) {
                if ("inspection".equals(document.source)) {
                    ids.add(document.id);
                }
            }
            for (String id : ids) {
                removeDocumentLocked(id);
            }
        }
        Map<String, Object> filter = new HashMap<>();
        filter.put("must", List.of(matchCondition("batchId", activeBatchId)));
        filter.put("must_not", List.of(matchCondition("source", "manual")));
        deleteQdrant(filter);
    }

    public List<KnowledgeHit> searchHits(String question, int topK) {
        if (question == null || question.isBlank()) {
            return List.of();
        }
        int actualTopK = Math.max(1, topK);
        float[] queryVector = embedOrNull(question);
        if (isQdrantEnabled() && queryVector != null) {
            List<KnowledgeHit> qdrantMatches = searchHitsFromQdrant(queryVector, actualTopK);
            if (!qdrantMatches.isEmpty()) {
                return qdrantMatches;
            }
        }
        synchronized (localKnowledge) {
            if (localKnowledge.isEmpty()) {
                return List.of();
            }
            if (queryVector == null) {
                return topLocalHits(actualTopK);
            }
        }
        List<ScoredText> scored = new ArrayList<>(localVectors.size());
        for (Map.Entry<String, float[]> entry : localVectors.entrySet()) {
            float[] vector = entry.getValue();
            if (vector == null || vector.length == 0) {
                continue;
            }
            scored.add(new ScoredText(entry.getKey(), cosineSimilarity(queryVector, vector)));
        }
        scored.sort((a, b) -> Double.compare(b.score, a.score));
        List<KnowledgeHit> result = new ArrayList<>();
        for (ScoredText item : scored) {
            String text = findLocalTextById(item.id);
            if (text == null) {
                continue;
            }
            result.add(hitOf(item.id, text, item.score));
            if (result.size() >= actualTopK) {
                break;
            }
        }
        if (result.isEmpty()) {
            synchronized (localKnowledge) {
                return topLocalHits(actualTopK);
            }
        }
        return result;
    }

    public List<String> searchKnowledge(String question, int topK) {
        List<String> texts = new ArrayList<>();
        for (KnowledgeHit hit : searchHits(question, topK)) {
            if (StringUtils.hasText(hit.getText())) {
                texts.add(hit.getText());
            }
        }
        return texts;
    }

    private int addKnowledgeLocked(List<String> docs, StoredDocument document) {
        if (docs == null || docs.isEmpty()) {
            return 0;
        }
        int stored = 0;
        for (String text : docs) {
            if (!StringUtils.hasText(text)) {
                continue;
            }
            String id = UUID.randomUUID().toString();
            localKnowledge.add(text);
            localTextById.put(id, text);
            if (document != null) {
                document.chunkIds.add(id);
                chunkToDoc.put(id, document.id);
                if (!StringUtils.hasText(document.preview)) {
                    document.preview = previewOf(text);
                }
            }
            float[] vector = embedOrNull(text);
            if (vector != null) {
                localVectors.put(id, vector);
            }
            if (isQdrantEnabled() && vector != null) {
                upsertQdrantPoint(id, text, vector, document);
            }
            stored++;
        }
        return stored;
    }

    private boolean removeDocumentLocked(String docId) {
        StoredDocument document = documents.remove(docId);
        if (document == null) {
            return false;
        }
        for (String chunkId : document.chunkIds) {
            String text = localTextById.remove(chunkId);
            localVectors.remove(chunkId);
            chunkToDoc.remove(chunkId);
            if (text != null) {
                localKnowledge.remove(text);
            }
        }
        return true;
    }

    public String getProviderSummary() {
        if (isQdrantEnabled() && embeddingModel != null) {
            return "qdrant (spring-ai-embedding + qdrant-http)";
        }
        if (embeddingModel != null) {
            return "in-memory (spring-ai-embedding)";
        }
        return "in-memory-fallback";
    }

    private float[] embedOrNull(String text) {
        if (embeddingModel == null || !StringUtils.hasText(text)) {
            return null;
        }
        try {
            float[] vector = embeddingModel.embed(text);
            return vector == null || vector.length == 0 ? null : vector;
        } catch (Exception ex) {
            log.warn("Embedding failed, fallback to plain retrieval: {}", ex.getMessage());
            return null;
        }
    }

    private boolean isQdrantEnabled() {
        return "qdrant".equalsIgnoreCase(properties.getVectorProvider());
    }

    private void upsertQdrantPoint(String id, String text, float[] vector, StoredDocument document) {
        AgentProperties.Qdrant cfg = properties.getQdrant();
        if (restClient == null || cfg == null || !StringUtils.hasText(cfg.getHost()) || !StringUtils.hasText(cfg.getCollectionName())) {
            return;
        }
        ensureQdrantCollection(cfg, vector.length);
        String url = qdrantBaseUrl(cfg) + "/collections/" + cfg.getCollectionName() + "/points";
        Map<String, Object> point = new HashMap<>();
        point.put("id", id);
        point.put("vector", vector);
        Map<String, Object> payload = new HashMap<>();
        payload.put("text", text);
        payload.put("batchId", activeBatchId);
        if (document != null) {
            payload.put("docId", document.id);
            payload.put("title", document.title);
            payload.put("category", document.category);
            payload.put("source", document.source);
        }
        point.put("payload", payload);
        Map<String, Object> body = new HashMap<>();
        body.put("points", List.of(point));
        try {
            putJson(url, body, qdrantHeaders(cfg));
        } catch (Exception ex) {
            log.warn("Qdrant upsert failed, fallback local search only: {}", ex.getMessage());
        }
    }

    private void deleteStaleQdrantPoints() {
        AgentProperties.Qdrant cfg = properties.getQdrant();
        if (!isQdrantEnabled() || cfg == null || !StringUtils.hasText(cfg.getHost()) || !StringUtils.hasText(cfg.getCollectionName())) {
            return;
        }
        String url = qdrantBaseUrl(cfg) + "/collections/" + cfg.getCollectionName() + "/points/delete";
        try {
            postJson(url, qdrantDeleteBody(), qdrantHeaders(cfg));
        } catch (Exception ex) {
            log.warn("Qdrant delete stale points failed, keep memory search: {}", ex.getMessage());
        }
    }

    Map<String, Object> qdrantSearchBody(float[] queryVector, int limit) {
        Map<String, Object> body = new HashMap<>();
        body.put("vector", queryVector);
        body.put("limit", limit);
        body.put("with_payload", true);
        body.put("filter", batchFilter("must", activeBatchId));
        return body;
    }

    Map<String, Object> qdrantDeleteBody() {
        Map<String, Object> body = new HashMap<>();
        body.put("filter", batchFilter("must_not", activeBatchId));
        return body;
    }

    String currentBatchId() {
        return activeBatchId;
    }

    private Map<String, Object> batchFilter(String clause, String batchId) {
        return matchFilter(clause, "batchId", batchId);
    }

    private Map<String, Object> matchFilter(String clause, String key, String value) {
        Map<String, Object> filter = new HashMap<>();
        filter.put(clause, List.of(matchCondition(key, value)));
        return filter;
    }

    private Map<String, Object> matchCondition(String key, String value) {
        Map<String, Object> match = new HashMap<>();
        match.put("value", value);
        Map<String, Object> condition = new HashMap<>();
        condition.put("key", key);
        condition.put("match", match);
        return condition;
    }

    private void deleteQdrant(Map<String, Object> filter) {
        AgentProperties.Qdrant cfg = properties.getQdrant();
        if (!isQdrantEnabled() || restClient == null || cfg == null || !StringUtils.hasText(cfg.getHost()) || !StringUtils.hasText(cfg.getCollectionName())) {
            return;
        }
        String url = qdrantBaseUrl(cfg) + "/collections/" + cfg.getCollectionName() + "/points/delete";
        Map<String, Object> body = new HashMap<>();
        body.put("filter", filter);
        try {
            postJson(url, body, qdrantHeaders(cfg));
        } catch (Exception ex) {
            log.warn("Qdrant delete points failed, keep memory search: {}", ex.getMessage());
        }
    }

    List<String> searchFromQdrant(float[] queryVector, int limit) {
        List<String> docs = new ArrayList<>();
        for (KnowledgeHit hit : searchHitsFromQdrant(queryVector, limit)) {
            if (StringUtils.hasText(hit.getText())) {
                docs.add(hit.getText());
            }
        }
        return docs;
    }

    private List<KnowledgeHit> searchHitsFromQdrant(float[] queryVector, int limit) {
        AgentProperties.Qdrant cfg = properties.getQdrant();
        if (restClient == null || cfg == null || !StringUtils.hasText(cfg.getHost()) || !StringUtils.hasText(cfg.getCollectionName())) {
            return List.of();
        }
        String url = qdrantBaseUrl(cfg) + "/collections/" + cfg.getCollectionName() + "/points/search";
        Map<String, Object> body = qdrantSearchBody(queryVector, limit);
        try {
            Map<String, Object> response = postJson(url, body, qdrantHeaders(cfg));
            if (response == null) {
                return List.of();
            }
            Object result = response.get("result");
            if (!(result instanceof List<?> points)) {
                return List.of();
            }
            List<KnowledgeHit> hits = new ArrayList<>();
            for (Object item : points) {
                if (!(item instanceof Map<?, ?> pointMap)) {
                    continue;
                }
                Object payloadObj = pointMap.get("payload");
                if (!(payloadObj instanceof Map<?, ?> payload)) {
                    continue;
                }
                Object text = payload.get("text");
                if (text == null || !StringUtils.hasText(String.valueOf(text))) {
                    continue;
                }
                KnowledgeHit hit = new KnowledgeHit();
                hit.setText(String.valueOf(text));
                hit.setScore(pointMap.get("score") instanceof Number number ? number.doubleValue() : 0d);
                if (payload.get("docId") != null) {
                    hit.setDocId(String.valueOf(payload.get("docId")));
                }
                if (payload.get("title") != null) {
                    hit.setTitle(String.valueOf(payload.get("title")));
                }
                hits.add(hit);
            }
            return hits;
        } catch (Exception ex) {
            log.warn("Qdrant search failed, fallback local search: {}", ex.getMessage());
            return List.of();
        }
    }

    private void ensureQdrantCollection(AgentProperties.Qdrant cfg, int vectorSize) {
        String url = qdrantBaseUrl(cfg) + "/collections/" + cfg.getCollectionName();
        Map<String, Object> vectors = new HashMap<>();
        vectors.put("size", vectorSize);
        vectors.put("distance", "Cosine");
        Map<String, Object> body = new HashMap<>();
        body.put("vectors", vectors);
        try {
            putJson(url, body, qdrantHeaders(cfg));
        } catch (Exception ex) {
            log.debug("Qdrant ensure collection skipped: {}", ex.getMessage());
        }
    }

    private void putJson(String url, Object body, HttpHeaders headers) {
        restClient.put()
                .uri(url)
                .headers(httpHeaders -> httpHeaders.addAll(headers))
                .body(body)
                .retrieve()
                .toBodilessEntity();
    }

    private Map<String, Object> postJson(String url, Object body, HttpHeaders headers) {
        return restClient.post()
                .uri(url)
                .headers(httpHeaders -> httpHeaders.addAll(headers))
                .body(body)
                .retrieve()
                .body(new ParameterizedTypeReference<>() {
                });
    }

    private HttpHeaders qdrantHeaders(AgentProperties.Qdrant cfg) {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        if (cfg != null && StringUtils.hasText(cfg.getApiKey())) {
            headers.add("api-key", cfg.getApiKey().trim());
        }
        return headers;
    }

    private String qdrantBaseUrl(AgentProperties.Qdrant cfg) {
        String protocol = cfg.isUseTls() ? "https" : "http";
        return protocol + "://" + cfg.getHost().trim() + ":" + cfg.getPort();
    }

    private List<KnowledgeHit> topLocalHits(int limit) {
        List<KnowledgeHit> result = new ArrayList<>();
        for (String text : localKnowledge) {
            result.add(hitOf(chunkIdOf(text), text, 0d));
            if (result.size() >= limit) {
                break;
            }
        }
        return result;
    }

    private KnowledgeHit hitOf(String chunkId, String text, double score) {
        KnowledgeHit hit = new KnowledgeHit();
        hit.setText(text);
        hit.setScore(score);
        String docId = chunkId == null ? null : chunkToDoc.get(chunkId);
        hit.setDocId(docId);
        StoredDocument document = docId == null ? null : documents.get(docId);
        if (document != null) {
            hit.setTitle(document.title);
        }
        return hit;
    }

    private String chunkIdOf(String text) {
        for (Map.Entry<String, String> entry : localTextById.entrySet()) {
            if (text.equals(entry.getValue())) {
                return entry.getKey();
            }
        }
        return null;
    }

    private String previewOf(String text) {
        StringBuilder body = new StringBuilder();
        for (String line : text.split("\n")) {
            String trimmed = line.trim();
            if (trimmed.isEmpty() || trimmed.startsWith("来源:") || trimmed.startsWith("段落序号:")) {
                continue;
            }
            if (body.length() > 0) {
                body.append(' ');
            }
            body.append(trimmed);
            if (body.length() >= 120) {
                break;
            }
        }
        String value = body.toString().trim();
        if (value.length() > 120) {
            return value.substring(0, 120);
        }
        return value.isEmpty() ? text : value;
    }

    private String findLocalTextById(String id) {
        return id == null ? null : localTextById.get(id);
    }

    private double cosineSimilarity(float[] left, float[] right) {
        int len = Math.min(left.length, right.length);
        if (len == 0) {
            return -1d;
        }
        double dot = 0d;
        double leftNorm = 0d;
        double rightNorm = 0d;
        for (int i = 0; i < len; i++) {
            dot += left[i] * right[i];
            leftNorm += left[i] * left[i];
            rightNorm += right[i] * right[i];
        }
        if (leftNorm == 0d || rightNorm == 0d) {
            return -1d;
        }
        return dot / (Math.sqrt(leftNorm) * Math.sqrt(rightNorm));
    }

    private static final class ScoredText {
        private final String id;
        private final double score;

        private ScoredText(String id, double score) {
            this.id = id;
            this.score = score;
        }
    }

    private static final class StoredDocument {
        private String id;
        private String title;
        private String category;
        private String source;
        private long createdAt;
        private String preview;
        private final List<String> chunkIds = new ArrayList<>();

        private KnowledgeDocument toView() {
            KnowledgeDocument view = new KnowledgeDocument();
            view.setId(id);
            view.setTitle(title);
            view.setCategory(category);
            view.setSource(source);
            view.setChunkCount(chunkIds.size());
            view.setCreatedAt(createdAt);
            view.setPreview(preview);
            return view;
        }
    }
}
