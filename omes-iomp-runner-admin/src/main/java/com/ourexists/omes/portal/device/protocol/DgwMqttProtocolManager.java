package com.ourexists.omes.portal.device.protocol;

import com.alibaba.fastjson2.JSON;
import com.alibaba.fastjson2.JSONObject;
import com.ourexists.era.framework.core.exceptions.BusinessException;
import com.ourexists.era.framework.core.exceptions.EraCommonException;
import com.ourexists.era.framework.core.user.UserContext;
import com.ourexists.era.framework.core.utils.RemoteHandleUtils;
import com.ourexists.omes.device.core.equip.cache.EquipRealtime;
import com.ourexists.omes.device.core.equip.cache.EquipRealtimeManager;
import com.ourexists.omes.device.core.equip.protocol.ProtocolConnect;
import com.ourexists.omes.device.feign.GatewayFeign;
import com.ourexists.omes.device.model.GatewayDto;
import com.ourexists.omes.portal.device.collect.DgwEquipDataParser;
import com.ourexists.omes.portal.device.gateway.GatewayRuntimeService;
import com.ourexists.omes.portal.device.protocol.dgw.DgwClient;
import com.ourexists.omes.portal.device.protocol.dgw.DgwHttpConnectSupport;
import com.ourexists.omes.portal.device.protocol.dgw.DgwPointAddress;
import com.ourexists.omes.portal.device.protocol.dgw.DgwRealtimePayloadParser;
import com.ourexists.omes.portal.device.protocol.dgw.DgwRealtimePayloadParser.ParsedDevice;
import com.ourexists.omes.portal.mq.EquipRealtimeStreamOutbound;
import lombok.extern.slf4j.Slf4j;
import org.eclipse.paho.client.mqttv3.IMqttMessageListener;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;
import org.springframework.util.CollectionUtils;
import org.springframework.util.StringUtils;

import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * DGW_MQTT：订阅北向设备主体报文（snapshot / change），按 messageId 去重。
 * uri = MQTT Broker；回写走父类 MQTT write（DGW 载荷）；目录走 params.httpUri。
 */
@Slf4j
@Component
public class DgwMqttProtocolManager extends AbstractMqttProtocolManager {

    private static final int MESSAGE_ID_CACHE = 4096;

    private final Map<String, Map<String, String>> deviceIdIndex = new ConcurrentHashMap<>();
    private final Map<String, Map<String, Boolean>> seenMessageIds = new ConcurrentHashMap<>();
    private final Map<String, Map<String, Map<String, Object>>> lastPointValues = new ConcurrentHashMap<>();

    @Autowired
    private DgwClient dgwClient;

    @Autowired
    private DgwEquipDataParser equipDataParser;

    @Autowired
    private EquipRealtimeManager equipRealtimeManager;

    @Autowired
    private EquipRealtimeStreamOutbound equipRealtimeStreamOutbound;

    @Autowired
    private GatewayFeign gatewayFeign;

    @Override
    public String protocol() {
        return DgwHttpConnectSupport.PROTOCOL_DGW_MQTT;
    }

    @Override
    public synchronized boolean start(ProtocolConnect gw) {
        if (gw == null || !StringUtils.hasText(gw.getId())) {
            return false;
        }
        if (!StringUtils.hasText(DgwHttpConnectSupport.httpUriFromParams(gw.getParams()))) {
            log.warn("DGW_MQTT start skipped: params.httpUri empty, connectId={}", gw.getId());
            return false;
        }
        return super.start(gw);
    }

    @Override
    public synchronized boolean stop(String gatewayId) {
        deviceIdIndex.remove(gatewayId);
        seenMessageIds.remove(gatewayId);
        lastPointValues.remove(gatewayId);
        return super.stop(gatewayId);
    }

    @Override
    protected boolean useDgwWriteTopicDefault() {
        return true;
    }

    @Override
    protected byte[] buildWritePayload(ProtocolConnect connect, String address, Object value) {
        String[] parts = DgwPointAddress.decode(address);
        String deviceKey = parts[0];
        String pointCode = parts[1];
        if (!StringUtils.hasText(pointCode)) {
            log.warn("DGW_MQTT write skipped: point code empty, connectId={}", connect.getId());
            return null;
        }
        String deviceId = resolveDeviceId(connect.getId(), connect, deviceKey);
        if (!StringUtils.hasText(deviceId)) {
            throw new BusinessException("未找到 DGW 设备，请确认已收到实时数据或 HTTP 目录可用");
        }
        // 与 omes-dgw DevicePointWriteMqttCommand 对齐
        JSONObject body = new JSONObject();
        body.put("externalCommandId", UUID.randomUUID().toString().replace("-", ""));
        body.put("deviceId", deviceId);
        body.put("code", pointCode.trim());
        body.put("value", value);
        return body.toJSONString().getBytes(StandardCharsets.UTF_8);
    }

    @Override
    protected ProtocolConnect connectSnapshot(String connectId) {
        ProtocolConnect cached = super.connectSnapshot(connectId);
        if (cached != null) {
            return cached;
        }
        try {
            GatewayDto gateway = RemoteHandleUtils.getDataFormResponse(gatewayFeign.selectById(connectId));
            if (gateway == null) {
                return null;
            }
            return GatewayRuntimeService.toConnect(gateway);
        } catch (EraCommonException e) {
            log.warn("Load DGW_MQTT gateway failed, connectId={}: {}", connectId, e.getMessage());
            return null;
        }
    }

    @Override
    protected IMqttMessageListener getListener(ProtocolConnect gw) {
        return (topic, message) -> {
            UserContext.defaultTenant();
            String payload = decodePayload(message.getPayload());
            if (payload == null) {
                return;
            }
            try {
                onPayload(gw, payload);
            } catch (Exception e) {
                log.warn("DGW_MQTT parse failed connectId={} topic={}: {}", gw.getId(), topic, e.getMessage());
            }
        };
    }

    void onPayload(ProtocolConnect connect, String payload) {
        JSONObject root;
        try {
            root = JSON.parseObject(payload);
        } catch (Exception e) {
            log.warn("DGW_MQTT JSON invalid connectId={}: {}", connect.getId(), e.getMessage());
            return;
        }
        ParsedDevice parsed = DgwRealtimePayloadParser.parse(root);
        if (parsed == null || !StringUtils.hasText(parsed.deviceCode())) {
            return;
        }
        if (StringUtils.hasText(parsed.messageId()) && !rememberMessageId(connect.getId(), parsed.messageId())) {
            return;
        }
        rememberDevice(connect.getId(), parsed.deviceId(), parsed.deviceCode());
        List<EquipRealtime> equips = equipRealtimeManager.listByGwId(connect.getId());
        if (CollectionUtils.isEmpty(equips)) {
            return;
        }
        EquipRealtime equip = match(equips, parsed.deviceCode());
        if (equip == null) {
            return;
        }
        Map<String, Object> previous = lastPointValues
                .getOrDefault(connect.getId(), Map.of())
                .getOrDefault(parsed.deviceCode(), Collections.emptyMap());
        Map<String, Object> merged = DgwRealtimePayloadParser.mergeValues(
                parsed.messageType(), previous, parsed.values());
        lastPointValues
                .computeIfAbsent(connect.getId(), id -> new ConcurrentHashMap<>())
                .put(parsed.deviceCode(), merged);
        EquipRealtime result = equipDataParser.parse(equip, parsed.online(), merged);
        if (result != null) {
            equipRealtimeStreamOutbound.send(result);
        }
    }

    private boolean rememberMessageId(String connectId, String messageId) {
        Map<String, Boolean> seen = seenMessageIds.computeIfAbsent(connectId, id ->
                Collections.synchronizedMap(new LinkedHashMap<>(256, 0.75f, true) {
                    @Override
                    protected boolean removeEldestEntry(Map.Entry<String, Boolean> eldest) {
                        return size() > MESSAGE_ID_CACHE;
                    }
                }));
        synchronized (seen) {
            if (seen.containsKey(messageId)) {
                return false;
            }
            seen.put(messageId, Boolean.TRUE);
            return true;
        }
    }

    private EquipRealtime match(List<EquipRealtime> equips, String deviceCode) {
        for (EquipRealtime equip : equips) {
            if (equip != null && deviceCode.equals(equip.getSelfCode())) {
                return equip;
            }
        }
        return null;
    }

    private void rememberDevice(String connectId, String deviceId, String deviceCode) {
        if (!StringUtils.hasText(deviceId) || !StringUtils.hasText(deviceCode)) {
            return;
        }
        deviceIdIndex.computeIfAbsent(connectId, key -> new ConcurrentHashMap<>()).put(deviceCode, deviceId);
    }

    private String resolveDeviceId(String connectId, ProtocolConnect mqttConnect, String deviceKey) {
        if (!StringUtils.hasText(deviceKey)) {
            return null;
        }
        Map<String, String> index = deviceIdIndex.get(connectId);
        if (index != null && StringUtils.hasText(index.get(deviceKey))) {
            return index.get(deviceKey);
        }
        if (!StringUtils.hasText(DgwHttpConnectSupport.httpUriFromParams(mqttConnect.getParams()))) {
            return null;
        }
        try {
            ProtocolConnect httpConnect = DgwHttpConnectSupport.httpConnect(mqttConnect);
            String deviceId = dgwClient.resolveDeviceId(httpConnect, deviceKey);
            if (StringUtils.hasText(deviceId)) {
                rememberDevice(connectId, deviceId, deviceKey);
            }
            return deviceId;
        } catch (Exception e) {
            log.warn("DGW_MQTT resolve deviceId via HTTP failed connectId={}: {}", connectId, e.getMessage());
            return null;
        }
    }
}
