package com.ourexists.omes.ai.knowledge.service;

import com.ourexists.omes.ai.config.AgentProperties;
import com.ourexists.omes.ai.knowledge.model.KnowledgeDocument;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

import java.util.List;
import java.util.Map;

import static org.hamcrest.Matchers.containsString;
import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.content;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

class InspectionKnowledgeServiceTest {

    @Test
    void searchBodyFiltersTheActiveBatch() {
        InspectionKnowledgeService service = service(null);
        Map<String, Object> body = service.qdrantSearchBody(new float[]{0.1f}, 2);
        assertEquals(service.currentBatchId(), batchValue(body, "must"));
    }

    @Test
    void deleteBodyDropsPointsOutsideTheActiveBatch() {
        InspectionKnowledgeService service = service(null);
        assertEquals(service.currentBatchId(), batchValue(service.qdrantDeleteBody(), "must_not"));
    }

    @Test
    void searchPostsBatchFilter() {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        InspectionKnowledgeService service = service(builder.build());
        server.expect(requestTo(containsString("/points/search")))
                .andExpect(content().string(containsString(service.currentBatchId())))
                .andRespond(withSuccess("{\"result\":[]}", MediaType.APPLICATION_JSON));

        service.searchFromQdrant(new float[]{0.2f}, 3);

        server.verify();
    }

    @Test
    void clearInspectionKeepsManualDocuments() {
        InspectionKnowledgeService service = service(null);
        KnowledgeDocument manual = service.addDocument("轴承手册", "asset", "manual", List.of("轴承更换步骤：先断电"));
        service.addDocument("泵组点检", "inspection", "inspection", List.of("泵组振动偏大"));

        service.clearInspectionKnowledge();

        assertEquals(List.of(manual.getId()), service.listDocuments().stream().map(KnowledgeDocument::getId).toList());
        assertEquals(List.of("轴承更换步骤：先断电"), service.searchKnowledge("轴承", 1));
        assertTrue(service.deleteDocument(manual.getId()));
        assertEquals(List.of(), service.listDocuments());
    }

    @Test
    void deleteFailureDoesNotBreakMemorySearch() {
        RestClient restClient = mock(RestClient.class);
        when(restClient.post()).thenThrow(new IllegalStateException("qdrant down"));
        InspectionKnowledgeService service = service(restClient);
        assertDoesNotThrow(() -> service.replaceKnowledge(List.of("泵组点检记录")));
        assertEquals(List.of("泵组点检记录"), service.searchKnowledge("泵", 1));
    }

    private static InspectionKnowledgeService service(RestClient restClient) {
        AgentProperties properties = new AgentProperties();
        properties.setVectorProvider("qdrant");
        properties.getQdrant().setHost("127.0.0.1");
        properties.getQdrant().setPort(6333);
        properties.getQdrant().setCollectionName("omes_inspection_kb");
        return new InspectionKnowledgeService(properties, null, restClient);
    }

    @SuppressWarnings("unchecked")
    private static String batchValue(Map<String, Object> body, String clause) {
        Map<String, Object> filter = (Map<String, Object>) body.get("filter");
        List<Map<String, Object>> conditions = (List<Map<String, Object>>) filter.get(clause);
        Map<String, Object> match = (Map<String, Object>) conditions.get(0).get("match");
        return String.valueOf(match.get("value"));
    }
}
