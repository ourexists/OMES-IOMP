package com.ourexists.omes.portal.device.mock;

import com.ourexists.era.framework.core.user.UserContext;
import com.ourexists.omes.device.core.equip.cache.EquipRealtimeManager;
import com.ourexists.omes.device.core.workshop.cache.WorkshopRealtimeManager;
import com.ourexists.omes.device.enums.ConnectValidTypeEnum;
import com.ourexists.omes.device.mock.MockEquipContract;
import com.ourexists.omes.device.model.EquipAttr;
import com.ourexists.omes.device.model.EquipConfigDetail;
import com.ourexists.omes.device.model.ProductAttrConfig;
import com.ourexists.omes.device.model.WorkshopConfigCollectAttr;
import com.ourexists.omes.device.model.WorkshopConfigCollectDetail;
import com.ourexists.omes.device.model.WorkshopConfigCollectDto;
import com.ourexists.omes.device.model.WorkshopDto;
import com.ourexists.omes.device.pojo.Equip;
import com.ourexists.omes.device.pojo.Gateway;
import com.ourexists.omes.device.pojo.Product;
import com.ourexists.omes.device.pojo.ProductModel;
import com.ourexists.omes.device.pojo.Workshop;
import com.ourexists.omes.device.service.EquipService;
import com.ourexists.omes.device.service.GatewayService;
import com.ourexists.omes.device.service.GwBindingService;
import com.ourexists.omes.device.service.ProductModelService;
import com.ourexists.omes.device.service.ProductService;
import com.ourexists.omes.device.service.WorkshopConfigCollectService;
import com.ourexists.omes.device.service.WorkshopService;
import com.ourexists.omes.device.viewer.WorkshopViewer;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.util.StringUtils;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;

/**
 * 启动时写入与 mock 发送端相同数量的设备、场景和一条 MQTT 网关。
 * shortcut: 已有产品 MOCK-PUMP 就整批跳过，要改数量先删这批模拟档案。
 * shortcut: 场景采集项和设备报文共用 temp/pressure/level，后上报的设备会盖掉场景值。
 */
@Slf4j
@Component
@Order(50)
@ConditionalOnProperty(name = "omes.mock.data.enabled", havingValue = "true")
public class MockEquipDataSeeder implements ApplicationRunner {

    private static final int BATCH = 200;

    @Value("${omes.mock.data.count:1000}")
    private int count;

    @Value("${omes.mock.data.broker:tcp://127.0.0.1:1883}")
    private String broker;

    @Value("${omes.mock.data.topic:omes/mock/equip}")
    private String topic;

    @Value("${omes.mock.data.username:}")
    private String username;

    @Value("${omes.mock.data.password:}")
    private String password;

    @Autowired
    private ProductService productService;
    @Autowired
    private ProductModelService productModelService;
    @Autowired
    private GatewayService gatewayService;
    @Autowired
    private WorkshopService workshopService;
    @Autowired
    private WorkshopViewer workshopViewer;
    @Autowired
    private WorkshopConfigCollectService workshopConfigCollectService;
    @Autowired
    private EquipService equipService;
    @Autowired
    private GwBindingService gwBindingService;
    @Autowired
    private EquipRealtimeManager equipRealtimeManager;
    @Autowired
    private WorkshopRealtimeManager workshopRealtimeManager;

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void run(ApplicationArguments args) {
        if (count < 1) {
            log.warn("mock equip seed skipped: count={}", count);
            return;
        }
        UserContext.defaultHandle();
        if (productService.getByCode(MockEquipContract.PRODUCT_CODE) != null) {
            log.info("mock equip data already present ({}), skip", MockEquipContract.PRODUCT_CODE);
            return;
        }
        Product product = saveProduct();
        ProductModel model = saveModel(product.getCode());
        Gateway gateway = saveGateway();
        List<String> lineCodes = saveScenes(gateway.getId());
        saveEquips(model.getId(), gateway.getId(), lineCodes);
        equipRealtimeManager.reload();
        workshopRealtimeManager.reload();
        log.info("mock equip seeded devices={} lines={} gateway={} topic={}",
                count, lineCodes.size(), gateway.getServerName(), gateway.getTopic());
    }

    private Product saveProduct() {
        Product product = new Product()
                .setName("模拟泵站")
                .setCode(MockEquipContract.PRODUCT_CODE);
        ProductAttrConfig config = new ProductAttrConfig();
        config.setAttrs(attrs());
        product.setAttrConfig(config);
        productService.save(product);
        return product;
    }

    private ProductModel saveModel(String productCode) {
        EquipConfigDetail config = new EquipConfigDetail();
        config.setRunMap(MockEquipContract.KEY_RUN);
        config.setAttrs(attrs());
        ProductModel model = new ProductModel()
                .setProductCode(productCode)
                .setName("标准型")
                .setCode(MockEquipContract.MODEL_CODE)
                .setAttrConfig(config);
        productModelService.save(model);
        return model;
    }

    private Gateway saveGateway() {
        Gateway gateway = new Gateway()
                .setServerName(MockEquipContract.GATEWAY_NAME)
                .setProtocol("MQTT")
                .setUri(broker)
                .setTopic(topic)
                .setEnabled(true)
                .setValidType(ConnectValidTypeEnum.NONE.getCode());
        if (StringUtils.hasText(username) && StringUtils.hasText(password)) {
            gateway.setUsername(username).setPassword(password);
        }
        gatewayService.save(gateway);
        return gateway;
    }

    private List<String> saveScenes(String gwId) {
        int lines = MockEquipContract.lineCount(count);
        int areas = MockEquipContract.areaCount(count);
        Workshop site = addWorkshop("模拟现场", MockEquipContract.SITE_CODE, null,
                "本地模拟现场", point(0, 0, true), point(0, 0, false));
        List<String> lineCodes = new ArrayList<>(lines);
        for (int area = 0; area < areas; area++) {
            Workshop areaNode = addWorkshop(
                    "模拟片区" + String.format("%02d", area + 1),
                    MockEquipContract.areaCode(area + 1),
                    site.getCode(),
                    "模拟片区",
                    point(area, 0, true),
                    point(area, 0, false));
            int from = area * MockEquipContract.LINES_PER_AREA;
            int to = Math.min(lines, from + MockEquipContract.LINES_PER_AREA);
            for (int line = from; line < to; line++) {
                int inArea = line - from;
                Workshop leaf = addWorkshop(
                        "模拟产线" + String.format("%03d", line + 1),
                        MockEquipContract.lineCode(line + 1),
                        areaNode.getCode(),
                        "模拟产线",
                        point(area, inArea, true),
                        point(area, inArea, false));
                lineCodes.add(leaf.getSelfCode());
                bindCollect(leaf.getId(), gwId);
            }
        }
        if (lineCodes.size() != lines) {
            throw new IllegalStateException("mock scene lines " + lineCodes.size() + " != " + lines);
        }
        return lineCodes;
    }

    private void saveEquips(String modelId, String gwId, List<String> lineCodes) {
        List<Equip> batch = new ArrayList<>(BATCH);
        Date enableDate = new Date();
        for (int i = 1; i <= count; i++) {
            String code = MockEquipContract.deviceCode(i);
            batch.add(new Equip()
                    .setName("模拟设备-" + code.substring(4))
                    .setSelfCode(code)
                    .setType(MockEquipContract.PRODUCT_CODE)
                    .setModelId(modelId)
                    .setWorkshopCode(lineCodes.get(MockEquipContract.lineOfDevice(i - 1)))
                    .setEnableDate(enableDate));
            if (batch.size() == BATCH) {
                flush(batch, gwId);
            }
        }
        flush(batch, gwId);
    }

    private void flush(List<Equip> batch, String gwId) {
        if (batch.isEmpty()) {
            return;
        }
        equipService.saveBatch(batch, BATCH);
        for (Equip equip : batch) {
            if (equip.getId() == null || equip.getId().isEmpty()) {
                throw new IllegalStateException("mock equip id missing: " + equip.getSelfCode());
            }
            gwBindingService.saveGatewayBinding(equip.getId(), gwId);
        }
        batch.clear();
    }

    private Workshop addWorkshop(String name, String selfCode, String pcode, String address,
                                 BigDecimal lng, BigDecimal lat) {
        workshopViewer.addOrUpdate(new WorkshopDto()
                .setName(name)
                .setSelfCode(selfCode)
                .setPcode(pcode)
                .setAddress(address)
                .setLng(lng)
                .setLat(lat));
        Workshop saved = workshopService.queryByCode(selfCode);
        if (saved == null || saved.getCode() == null) {
            throw new IllegalStateException("mock workshop missing: " + selfCode);
        }
        return saved;
    }

    private void bindCollect(String workshopId, String gwId) {
        WorkshopConfigCollectDetail detail = new WorkshopConfigCollectDetail();
        detail.setAttrs(List.of(
                collect("温度", MockEquipContract.KEY_TEMP, "℃", gwId),
                collect("压力", MockEquipContract.KEY_PRESSURE, "MPa", gwId),
                collect("液位", MockEquipContract.KEY_LEVEL, "m", gwId)));
        workshopConfigCollectService.addOrUpdate(new WorkshopConfigCollectDto()
                .setWorkshopId(workshopId)
                .setConfig(detail));
    }

    private static List<EquipAttr> attrs() {
        return List.of(
                attr("温度", MockEquipContract.KEY_TEMP, "℃"),
                attr("压力", MockEquipContract.KEY_PRESSURE, "MPa"),
                attr("液位", MockEquipContract.KEY_LEVEL, "m"));
    }

    private static EquipAttr attr(String name, String map, String unit) {
        return new EquipAttr()
                .setName(name)
                .setMap(map)
                .setUnit(unit)
                .setNeedCollect(true)
                .setFluctuationEnabled(false);
    }

    private static WorkshopConfigCollectAttr collect(String name, String map, String unit, String gwId) {
        return new WorkshopConfigCollectAttr()
                .setName(name)
                .setMap(map)
                .setUnit(unit)
                .setGwId(gwId)
                .setNeedCollect(true);
    }

    /** 末级产线铺在上海附近，供 GIS 点位。 */
    private static BigDecimal point(int area, int lineInArea, boolean lng) {
        double value = lng
                ? 121.40 + area * 0.03 + lineInArea * 0.002
                : 31.20 + area * 0.02 + lineInArea * 0.0015;
        return BigDecimal.valueOf(value).setScale(6, RoundingMode.HALF_UP);
    }
}
