package com.ourexists.omes.ai.shared.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.ourexists.omes.ai.web.BusinessException;
import com.ourexists.omes.ai.knowledge.model.InspectionReportRequest;
import com.ourexists.omes.ai.knowledge.model.InspectRecordDto;
import com.ourexists.omes.ai.knowledge.model.InspectRecordItemDto;
import com.ourexists.omes.ai.knowledge.model.InspectRecordPageQuery;
import org.springframework.stereotype.Service;

import java.time.Instant;
import java.util.Collections;
import java.util.Date;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.stream.Collectors;

@Service
public class InspectionRecordQueryService {

    private final PortalHttpClient portalHttpClient;
    private final ObjectMapper objectMapper;

    public InspectionRecordQueryService(PortalHttpClient portalHttpClient, ObjectMapper objectMapper) {
        this.portalHttpClient = portalHttpClient;
        this.objectMapper = objectMapper;
    }

    public List<InspectRecordDto> listRecords(InspectionReportRequest request) {
        int days = request.getDays() == null || request.getDays() <= 0 ? 7 : request.getDays();
        int limit = request.getLimit() == null || request.getLimit() <= 0 ? 50 : request.getLimit();
        Date start = Date.from(Instant.now().minusSeconds(days * 24L * 3600L));
        InspectRecordPageQuery query = new InspectRecordPageQuery();
        query.setRecordTimeStart(start);
        query.setTaskId(request.getTaskId());
        query.setEquipName(request.getEquipName());
        query.setPage(1);
        query.setPageSize(limit);
        return selectByPageViaPortal(query);
    }

    public List<InspectRecordDto> filterAbnormal(List<InspectRecordDto> records, Boolean onlyAbnormal) {
        if (!Boolean.TRUE.equals(onlyAbnormal)) {
            return records;
        }
        return records.stream().filter(this::isAbnormal).collect(Collectors.toList());
    }

    public int countAbnormal(List<InspectRecordDto> records) {
        int count = 0;
        for (InspectRecordDto item : records) {
            if (isAbnormal(item)) {
                count++;
            }
        }
        return count;
    }

    public boolean isAbnormal(InspectRecordDto record) {
        if (record == null || record.getItems() == null) {
            return false;
        }
        for (InspectRecordItemDto item : record.getItems()) {
            if (item != null && Objects.equals(item.getResult(), 1)) {
                return true;
            }
        }
        return false;
    }

    private List<InspectRecordDto> selectByPageViaPortal(InspectRecordPageQuery query) {
        Map<String, Object> payload = objectMapper.convertValue(query, new TypeReference<Map<String, Object>>() {
        });
        Map<String, Object> response = portalHttpClient.post("/inspection/record/selectByPage", payload);
        if (response == null) {
            return Collections.emptyList();
        }
        Object code = response.get("code");
        if (!(code instanceof Number) || ((Number) code).intValue() != 200) {
            throw new BusinessException(String.valueOf(response.getOrDefault("msg", "portal接口调用失败")));
        }
        Object data = response.get("data");
        if (!(data instanceof List<?> list)) {
            return Collections.emptyList();
        }
        return list.stream()
                .map(item -> objectMapper.convertValue(item, InspectRecordDto.class))
                .collect(Collectors.toList());
    }
}
