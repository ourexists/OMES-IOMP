package com.ourexists.omes.portal.device.protocol.dgw;

import com.alibaba.fastjson2.JSON;
import com.alibaba.fastjson2.JSONObject;
import com.ourexists.omes.device.core.equip.protocol.ProtocolConnect;
import org.springframework.util.StringUtils;

/**
 * DGW_MQTT：uri = Broker；目录走 params.httpUri；回写走 params.write（见 {@code MqttWriteConfig}）。
 */
public final class DgwHttpConnectSupport {

    public static final String PROTOCOL_DGW = "DGW";
    public static final String PROTOCOL_DGW_MQTT = "DGW_MQTT";

    private DgwHttpConnectSupport() {
    }

    public static boolean isDgwFamily(String protocol) {
        if (!StringUtils.hasText(protocol)) {
            return false;
        }
        String p = protocol.trim();
        return PROTOCOL_DGW.equalsIgnoreCase(p) || PROTOCOL_DGW_MQTT.equalsIgnoreCase(p);
    }

    public static ProtocolConnect httpConnect(ProtocolConnect connect) {
        if (connect == null) {
            return null;
        }
        if (!PROTOCOL_DGW_MQTT.equalsIgnoreCase(connect.getProtocol())) {
            return connect;
        }
        String httpUri = httpUriFromParams(connect.getParams());
        if (!StringUtils.hasText(httpUri)) {
            throw new IllegalStateException("DGW_MQTT 需在 params 配置 httpUri（DGW HTTP 地址，用于设备/点位目录）");
        }
        return new ProtocolConnect()
                .setId(connect.getId())
                .setServerName(connect.getServerName())
                .setUri(httpUri.trim())
                .setProtocol(PROTOCOL_DGW_MQTT)
                .setUsername(connect.getUsername())
                .setPassword(connect.getPassword())
                .setParams(connect.getParams())
                .setTopic(connect.getTopic())
                .setEnabled(connect.getEnabled())
                .setCollectCron(connect.getCollectCron());
    }

    public static String httpUriFromParams(String params) {
        if (!StringUtils.hasText(params)) {
            return null;
        }
        try {
            JSONObject root = JSON.parseObject(params);
            if (root == null) {
                return null;
            }
            String httpUri = root.getString("httpUri");
            if (!StringUtils.hasText(httpUri) && root.getJSONObject("http") != null) {
                httpUri = root.getJSONObject("http").getString("uri");
            }
            return StringUtils.hasText(httpUri) ? httpUri.trim() : null;
        } catch (Exception e) {
            return null;
        }
    }
}
