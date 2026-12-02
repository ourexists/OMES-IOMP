package com.ourexists.omes.ai.config;

import lombok.Getter;
import lombok.Setter;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.List;

@Getter
@Setter
@Component
@ConfigurationProperties(prefix = "ai.gateway")
public class GatewayIdentityProperties {

    /**
     * 与 SAS 下发的 x-omes-internal-key 比对。空则不校验，便于本地直连。
     */
    private String internalServiceKey = "";

    private List<String> publicPaths = new ArrayList<>();
}
