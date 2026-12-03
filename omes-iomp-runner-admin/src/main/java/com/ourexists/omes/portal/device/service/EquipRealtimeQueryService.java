package com.ourexists.omes.portal.device.service;

import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.ourexists.era.framework.core.exceptions.EraCommonException;
import com.ourexists.era.framework.core.model.vo.JsonResponseEntity;
import com.ourexists.era.framework.core.model.vo.Pagination;
import com.ourexists.era.framework.core.user.UserContext;
import com.ourexists.omes.device.core.equip.cache.EquipAttrRealtime;
import com.ourexists.omes.device.core.equip.cache.EquipRealtime;
import com.ourexists.omes.device.core.equip.cache.EquipRealtimeManager;
import com.ourexists.omes.device.feign.EquipFeign;
import com.ourexists.omes.device.model.EquipAttr;
import com.ourexists.omes.device.model.EquipDto;
import com.ourexists.omes.device.model.EquipPageQuery;
import com.ourexists.omes.device.model.EquipRealtimeScopeQuery;
import com.ourexists.omes.device.model.WorkshopEquipCount;
import com.ourexists.omes.device.model.WorkshopTreeNode;
import com.ourexists.omes.device.pojo.Equip;
import com.ourexists.omes.device.pojo.Product;
import com.ourexists.omes.device.pojo.Workshop;
import com.ourexists.omes.device.service.EquipService;
import com.ourexists.omes.device.service.ProductService;
import com.ourexists.omes.device.service.WorkshopService;
import com.ourexists.omes.portal.device.EquipUserWorkshopLimit;
import com.ourexists.omes.portal.device.cache.EquipRealtimeIndexRules;
import com.ourexists.omes.portal.device.cache.EquipRealtimeRedisKeys;
import com.ourexists.omes.portal.device.cache.EquipRealtimeRedisLua;
import com.ourexists.omes.portal.device.cache.WorkshopChainCache;
import com.ourexists.omes.portal.device.geo.WorkshopGeoStore;
import com.ourexists.omes.portal.device.model.EquipCountDto;
import com.ourexists.omes.portal.device.model.EquipRealtimePageQuery;
import com.ourexists.omes.portal.device.model.SceneMapPoint;
import lombok.Getter;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;
import org.springframework.util.CollectionUtils;
import org.springframework.util.StringUtils;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.TimeUnit;

@Service
public class EquipRealtimeQueryService {

    @Autowired
    private EquipService equipService;

    @Autowired
    private EquipFeign equipFeign;

    @Autowired
    private EquipRealtimeManager equipRealtimeManager;

    @Autowired
    private ProductService productService;

    @Autowired
    private WorkshopService workshopService;

    @Autowired
    private StringRedisTemplate stringRedisTemplate;

    @Autowired
    private WorkshopChainCache workshopChainCache;

    @Autowired
    private EquipUserWorkshopLimit workshopLimit;

    @Autowired
    private WorkshopGeoStore workshopGeoStore;

    public RealtimePage selectPage(EquipRealtimePageQuery query) throws EraCommonException {
        int page = EquipRealtimeIndexRules.clampPage(query == null ? null : query.getPage());
        int pageSize = EquipRealtimeIndexRules.clampPageSize(query == null ? null : query.getPageSize());
        List<String> authorized = workshopLimit.authorizedOrNull(query == null ? null : query.getLimitUserWorkshop());
        if (authorized != null && authorized.isEmpty()) {
            return new RealtimePage(List.of(), 0, page, pageSize, true);
        }
        String state = normalizeState(query == null ? null : query.getState());
        if (state == null) {
            return pageWithoutState(query, authorized, page, pageSize);
        }
        Scope scope = resolve(query.getWorkshopCode(), query.getNeedWorkshopCascade(), query.getName(), query.getSelfCode(), query.getType(), authorized);
        if (scope.empty) {
            return new RealtimePage(List.of(), 0, page, pageSize, true);
        }
        String tenantId = tenantId();
        String stateKey = stateKey(tenantId, state);
        EquipRealtimeIndexRules.PageBranch branch = EquipRealtimeIndexRules.pageBranch(
                scope.selfCode != null,
                scope.name != null,
                card(stateKey));
        return switch (branch) {
            case EXACT_SELF_CODE -> pageExact(scope, stateKey, page, pageSize);
            case MEMBER_IN -> pageByMembers(scope, tenantId, stateKey, page, pageSize);
            case SCAN -> canUseRedisCount(scope)
                    ? pageByIndex(scope, tenantId, stateKey, page, pageSize)
                    : pageByScan(scope, stateKey, page, pageSize);
        };
    }

    public EquipCountDto count(EquipPageQuery query) throws EraCommonException {
        EquipCountDto result = new EquipCountDto();
        List<String> authorized = workshopLimit.authorizedOrNull(query == null ? null : query.getLimitUserWorkshop());
        if (authorized != null && authorized.isEmpty()) {
            return result;
        }
        Scope scope = resolve(
                query == null ? null : query.getWorkshopCode(),
                query == null ? null : query.getNeedWorkshopCascade(),
                query == null ? null : query.getName(),
                query == null ? null : query.getSelfCode(),
                query == null ? null : query.getType(),
                authorized);
        if (scope.empty) {
            return result;
        }
        long total = structuralCount(scope, scope.name != null || !canUseRedisCount(scope));
        result.setTotal(sat(total));
        if (total == 0) {
            return result;
        }
        String tenantId = tenantId();
        long[] hits = stateHits(scope, tenantId, total);
        long online = hits[0];
        long run = hits[1];
        long stop = hits[2];
        long alarm = hits[3];
        result.setOnline(sat(online));
        result.setRun(sat(run));
        result.setStop(sat(stop));
        result.setAlarm(sat(alarm));
        result.setOffline(sat(Math.max(0, total - online)));
        result.setStopped(sat(Math.max(0, online - run)));
        return result;
    }

    /**
     * 地图一个点是一个有经纬度的场景。视野用 PostGIS；点太多时按网格聚合成场景数。
     * shortcut: 不处理跨日期变更线。账号被限制了场景范围时仍走原来的设备数聚合，不用视野查询。有名称或编号筛选且单场景超过 8000 台时，点的颜色只按总数。
     */
    public List<SceneMapPoint> selectSceneMap(EquipPageQuery query) throws EraCommonException {
        if (query == null) {
            query = new EquipPageQuery();
        }
        List<String> authorized = workshopLimit.authorizedOrNull(query.getLimitUserWorkshop());
        if (authorized != null) {
            if (authorized.isEmpty()) {
                return List.of();
            }
            query.setWorkshopCodes(authorized);
        }
        if (authorized == null && workshopGeoStore.ready() && query.getMinLng() != null && query.getMinLat() != null
                && query.getMaxLng() != null && query.getMaxLat() != null) {
            return selectSceneMapInView(query);
        }
        List<WorkshopEquipCount> counts = equipService.listWorkshopCounts(query);
        if (counts.isEmpty()) {
            return List.of();
        }
        counts.sort((a, b) -> Long.compare(b.getTotal(), a.getTotal()));
        if (counts.size() > 2000) {
            counts = new ArrayList<>(counts.subList(0, 2000));
        }
        List<String> codes = new ArrayList<>(counts.size());
        for (WorkshopEquipCount count : counts) {
            codes.add(count.getWorkshopCode());
        }
        List<Workshop> workshops = workshopService.queryByCodes(codes);
        java.util.Map<String, Workshop> byCode = new java.util.HashMap<>();
        if (workshops != null) {
            for (Workshop workshop : workshops) {
                if (workshop != null && StringUtils.hasText(workshop.getSelfCode())) {
                    byCode.put(workshop.getSelfCode(), workshop);
                }
            }
        }
        String name = blank(query.getName());
        String selfCode = blank(query.getSelfCode());
        String type = blank(query.getType());
        boolean structured = name == null && selfCode == null;
        String tenantId = tenantId();
        List<SceneMapPoint> points = new ArrayList<>();
        for (WorkshopEquipCount count : counts) {
            Workshop workshop = byCode.get(count.getWorkshopCode());
            double[] coord = sceneCoord(workshop);
            if (coord == null) {
                continue;
            }
            int total = sat(count.getTotal());
            int online;
            int running;
            int alarm;
            if (structured) {
                List<String> base = new ArrayList<>();
                base.add(EquipRealtimeRedisKeys.workshopExact(tenantId, count.getWorkshopCode()));
                if (type != null) {
                    base.add(EquipRealtimeRedisKeys.type(tenantId, type));
                }
                online = sat(cardOf(withState(EquipRealtimeRedisKeys.online(tenantId), base)));
                running = sat(cardOf(withState(EquipRealtimeRedisKeys.run(tenantId), base)));
                alarm = sat(cardOf(withState(EquipRealtimeRedisKeys.alarm(tenantId), base)));
            } else if (total <= EquipRealtimeIndexRules.MEMBER_IN_LIMIT) {
                EquipRealtimeScopeQuery scope = new EquipRealtimeScopeQuery()
                        .setName(name)
                        .setSelfCode(selfCode)
                        .setType(type)
                        .setWorkshopCodes(List.of(count.getWorkshopCode()));
                List<String> sns = equipService.listRealtimeSelfCodes(scope, EquipRealtimeIndexRules.MEMBER_IN_LIMIT);
                online = countMembers(EquipRealtimeRedisKeys.online(tenantId), sns);
                running = countMembers(EquipRealtimeRedisKeys.run(tenantId), sns);
                alarm = countMembers(EquipRealtimeRedisKeys.alarm(tenantId), sns);
            } else {
                online = total;
                running = 0;
                alarm = 0;
            }
            if (online > total) {
                online = total;
            }
            SceneMapPoint point = new SceneMapPoint();
            point.setSceneCode(workshop.getSelfCode());
            point.setSceneName(StringUtils.hasText(workshop.getName()) ? workshop.getName() : workshop.getSelfCode());
            point.setLng(coord[0]);
            point.setLat(coord[1]);
            point.setTotal(total);
            point.setOnline(online);
            point.setOffline(Math.max(0, total - online));
            point.setRunning(Math.min(running, total));
            point.setStopped(0);
            point.setAlarm(Math.min(alarm, total));
            points.add(point);
        }
        return points;
    }

    private List<SceneMapPoint> selectSceneMapInView(EquipPageQuery query) {
        String codePrefix = StringUtils.hasText(query.getWorkshopCode()) ? query.getWorkshopCode().trim() : null;
        List<WorkshopGeoStore.GeoScene> scenes = workshopGeoStore.view(
                query.getMinLng(), query.getMinLat(), query.getMaxLng(), query.getMaxLat(), codePrefix);
        String name = blank(query.getName());
        String selfCode = blank(query.getSelfCode());
        String type = blank(query.getType());
        boolean structured = name == null && selfCode == null;
        String tenantId = tenantId();
        java.util.Map<String, Integer> deviceTotals = deviceTotals(query, scenes);
        List<SceneMapPoint> points = new ArrayList<>(scenes.size());
        for (WorkshopGeoStore.GeoScene scene : scenes) {
            SceneMapPoint point = new SceneMapPoint();
            point.setLng(scene.lng());
            point.setLat(scene.lat());
            if (!StringUtils.hasText(scene.selfCode())) {
                point.setClustered(true);
                point.setSceneCode("c:" + scene.lng() + ":" + scene.lat());
                point.setSceneName(scene.total() + "个场景");
                point.setTotal(scene.total());
                List<String> codes = splitCodes(scene.codes());
                int devices = 0;
                for (String code : codes) {
                    devices += deviceTotals.getOrDefault(code, 0);
                }
                int online = 0;
                int running = 0;
                int alarm = 0;
                if (devices > 0 && structured) {
                    int[] hit = sumWorkshopStates(tenantId, type, codes);
                    online = Math.min(devices, hit[0]);
                    running = Math.min(devices, hit[1]);
                    alarm = Math.min(devices, hit[2]);
                } else if (devices > 0 && devices <= EquipRealtimeIndexRules.MEMBER_IN_LIMIT) {
                    EquipRealtimeScopeQuery scope = new EquipRealtimeScopeQuery()
                            .setName(name)
                            .setSelfCode(selfCode)
                            .setType(type)
                            .setWorkshopCodes(codes);
                    List<String> sns = equipService.listRealtimeSelfCodes(scope, EquipRealtimeIndexRules.MEMBER_IN_LIMIT);
                    online = Math.min(devices, countMembers(EquipRealtimeRedisKeys.online(tenantId), sns));
                    running = Math.min(devices, countMembers(EquipRealtimeRedisKeys.run(tenantId), sns));
                    alarm = Math.min(devices, countMembers(EquipRealtimeRedisKeys.alarm(tenantId), sns));
                } else if (devices > 0) {
                    // shortcut: 名称筛选下设备超过 8000 时不再逐台对状态，在线按设备总数计
                    online = devices;
                }
                point.setDevices(devices);
                point.setOnline(online);
                point.setOffline(Math.max(0, devices - online));
                point.setRunning(running);
                point.setAlarm(alarm);
                points.add(point);
                continue;
            }
            int total = deviceTotals.getOrDefault(scene.selfCode(), 0);
            int online = 0;
            int running = 0;
            int alarm = 0;
            if (total > 0 && structured) {
                List<String> base = new ArrayList<>();
                base.add(EquipRealtimeRedisKeys.workshopExact(tenantId, scene.selfCode()));
                if (type != null) {
                    base.add(EquipRealtimeRedisKeys.type(tenantId, type));
                }
                online = Math.min(total, sat(cardOf(withState(EquipRealtimeRedisKeys.online(tenantId), base))));
                running = Math.min(total, sat(cardOf(withState(EquipRealtimeRedisKeys.run(tenantId), base))));
                alarm = Math.min(total, sat(cardOf(withState(EquipRealtimeRedisKeys.alarm(tenantId), base))));
            }
            point.setSceneCode(scene.selfCode());
            point.setSceneName(StringUtils.hasText(scene.name()) ? scene.name() : scene.selfCode());
            point.setTotal(total);
            point.setOnline(online);
            point.setOffline(Math.max(0, total - online));
            point.setRunning(running);
            point.setAlarm(alarm);
            points.add(point);
        }
        return points;
    }

    private java.util.Map<String, Integer> deviceTotals(EquipPageQuery query, List<WorkshopGeoStore.GeoScene> scenes) {
        List<String> codes = new ArrayList<>();
        for (WorkshopGeoStore.GeoScene scene : scenes) {
            if (StringUtils.hasText(scene.selfCode())) {
                codes.add(scene.selfCode());
            } else {
                codes.addAll(splitCodes(scene.codes()));
            }
        }
        java.util.Map<String, Integer> totals = new java.util.HashMap<>();
        if (codes.isEmpty()) {
            return totals;
        }
        if (query.getWorkshopCodes() != null) {
            codes.retainAll(query.getWorkshopCodes());
            if (codes.isEmpty()) {
                return totals;
            }
        }
        EquipPageQuery countQuery = new EquipPageQuery();
        countQuery.setWorkshopCodes(codes);
        countQuery.setName(query.getName());
        countQuery.setSelfCode(query.getSelfCode());
        countQuery.setType(query.getType());
        for (WorkshopEquipCount count : equipService.listWorkshopCounts(countQuery)) {
            totals.put(count.getWorkshopCode(), sat(count.getTotal()));
        }
        return totals;
    }

    private int[] sumWorkshopStates(String tenantId, String type, List<String> codes) {
        int online = 0;
        int running = 0;
        int alarm = 0;
        String typeKey = type == null ? null : EquipRealtimeRedisKeys.type(tenantId, type);
        for (int i = 0; i < codes.size(); i += 400) {
            List<String> part = codes.subList(i, Math.min(i + 400, codes.size()));
            List<String> workshopKeys = new ArrayList<>(part.size());
            for (String code : part) {
                workshopKeys.add(EquipRealtimeRedisKeys.workshopExact(tenantId, code));
            }
            int[] hit = EquipRealtimeRedisLua.sumWorkshopStates(
                    stringRedisTemplate,
                    EquipRealtimeRedisKeys.online(tenantId),
                    EquipRealtimeRedisKeys.run(tenantId),
                    EquipRealtimeRedisKeys.alarm(tenantId),
                    typeKey,
                    workshopKeys);
            online = sat((long) online + hit[0]);
            running = sat((long) running + hit[1]);
            alarm = sat((long) alarm + hit[2]);
        }
        return new int[]{online, running, alarm};
    }

    private static List<String> splitCodes(String raw) {
        if (!StringUtils.hasText(raw)) {
            return List.of();
        }
        String[] parts = raw.split(",");
        List<String> codes = new ArrayList<>(parts.length);
        for (String part : parts) {
            if (StringUtils.hasText(part)) {
                codes.add(part.trim());
            }
        }
        return codes;
    }

    private static List<String> withState(String stateKey, List<String> rest) {
        List<String> keys = new ArrayList<>(rest.size() + 1);
        keys.add(stateKey);
        keys.addAll(rest);
        return keys;
    }

    /** 与前端 parseEquipLngLat 相同：空、0,0、越界都不当坐标。 */
    private static double[] sceneCoord(Workshop workshop) {
        if (workshop == null) {
            return null;
        }
        Double lng = coord(workshop.getLng());
        Double lat = coord(workshop.getLat());
        if (lng == null || lat == null) {
            return null;
        }
        if (lng == 0 && lat == 0) {
            return null;
        }
        if (Math.abs(lng) > 180 || Math.abs(lat) > 90) {
            return null;
        }
        return new double[]{lng, lat};
    }

    private static Double coord(BigDecimal value) {
        if (value == null) {
            return null;
        }
        return value.doubleValue();
    }

    private RealtimePage pageWithoutState(EquipRealtimePageQuery query, List<String> authorized, int page, int pageSize) {
        EquipPageQuery dto = new EquipPageQuery();
        dto.setRequirePage(true);
        dto.setPage(page);
        dto.setPageSize(pageSize);
        dto.setNeedRealtime(false);
        dto.setQueryConfig(false);
        dto.setQueryWorkshop(true);
        dto.setNeedWorkshopCascade(query != null && Boolean.TRUE.equals(query.getNeedWorkshopCascade()));
        dto.setWorkshopCode(blank(query == null ? null : query.getWorkshopCode()));
        dto.setName(blank(query == null ? null : query.getName()));
        dto.setSelfCode(blank(query == null ? null : query.getSelfCode()));
        dto.setType(blank(query == null ? null : query.getType()));
        if (authorized != null) {
            dto.setWorkshopCodes(authorized);
        }
        JsonResponseEntity<List<EquipDto>> response = equipFeign.selectByPage(dto);
        List<EquipDto> records = response == null || response.getData() == null ? new ArrayList<>() : response.getData();
        int total = 0;
        if (response != null && response.getPagination() != null && response.getPagination().getTotal() != null) {
            total = response.getPagination().getTotal();
        }
        overlay(records);
        return new RealtimePage(records, total, page, pageSize, true);
    }

    private RealtimePage pageExact(Scope scope, String stateKey, int page, int pageSize) {
        EquipRealtimeScopeQuery sql = scope.toSql();
        List<Equip> rows = equipService.scanRealtimeScope(sql, null, 1);
        if (rows.isEmpty() || !member(stateKey, rows.get(0).getSelfCode())) {
            return new RealtimePage(List.of(), 0, page, pageSize, true);
        }
        if (page > 1) {
            return new RealtimePage(List.of(), 1, page, pageSize, true);
        }
        return new RealtimePage(present(rows), 1, page, pageSize, true);
    }

    private RealtimePage pageByMembers(Scope scope, String tenantId, String stateKey, int page, int pageSize) {
        Set<String> members = stringRedisTemplate.opsForZSet().range(stateKey, 0, -1);
        if (members == null || members.isEmpty()) {
            return new RealtimePage(List.of(), 0, page, pageSize, true);
        }
        EquipRealtimeScopeQuery sql = scope.toSql();
        sql.setSelfCodes(new ArrayList<>(members));
        boolean redisTotal = canUseRedisCount(scope);
        Page<Equip> mpPage = equipService.pageRealtimeScope(sql, page, pageSize, !redisTotal);
        long total = redisTotal ? cardOf(intersectKeys(tenantId, stateKey, scope)) : mpPage.getTotal();
        return new RealtimePage(present(mpPage.getRecords()), sat(total), page, pageSize, true);
    }

    /** 大状态集按索引取当前页。扫描停在 5000 行，深页是空的。索引有、库里没有的编号会让该页少几条。 */
    private RealtimePage pageByIndex(Scope scope, String tenantId, String stateKey, int page, int pageSize) {
        List<String> keys = intersectKeys(tenantId, stateKey, scope);
        long total = cardOf(keys);
        long start = ((long) page - 1) * pageSize;
        if (start >= total) {
            return new RealtimePage(List.of(), sat(total), page, pageSize, true);
        }
        List<String> codes = EquipRealtimeRedisLua.sliceDesc(stringRedisTemplate, keys, start, pageSize);
        if (codes.isEmpty()) {
            return new RealtimePage(List.of(), sat(total), page, pageSize, true);
        }
        EquipRealtimeScopeQuery sql = scope.toSql();
        sql.setSelfCodes(codes);
        List<Equip> rows = equipService.pageRealtimeScope(sql, 1, codes.size(), false).getRecords();
        Map<String, Equip> byCode = new HashMap<>();
        if (rows != null) {
            for (Equip row : rows) {
                if (row != null && StringUtils.hasText(row.getSelfCode())) {
                    byCode.put(row.getSelfCode(), row);
                }
            }
        }
        List<Equip> ordered = new ArrayList<>(codes.size());
        for (String code : codes) {
            Equip row = byCode.get(code);
            if (row != null) {
                ordered.add(row);
            }
        }
        return new RealtimePage(present(ordered), sat(total), page, pageSize, true);
    }

    private RealtimePage pageByScan(Scope scope, String stateKey, int page, int pageSize) {
        long structural = structuralCount(scope, true);
        long total;
        boolean exact;
        if (structural <= EquipRealtimeIndexRules.MEMBER_IN_LIMIT) {
            total = countMembers(stateKey, equipService.listRealtimeSelfCodes(scope.toSql(), EquipRealtimeIndexRules.MEMBER_IN_LIMIT));
            exact = true;
        } else {
            total = structural;
            exact = false;
        }
        int skip = (page - 1) * pageSize;
        int need = skip + pageSize;
        List<Equip> matched = new ArrayList<>();
        String cursor = null;
        int scanned = 0;
        while (scanned < EquipRealtimeIndexRules.SCAN_MAX_ROWS && matched.size() < need) {
            int batch = Math.min(EquipRealtimeIndexRules.SCAN_BATCH, EquipRealtimeIndexRules.SCAN_MAX_ROWS - scanned);
            List<Equip> rows = equipService.scanRealtimeScope(scope.toSql(), cursor, batch);
            if (rows.isEmpty()) {
                break;
            }
            scanned += rows.size();
            cursor = rows.get(rows.size() - 1).getId();
            List<Double> scores = scores(stateKey, selfCodes(rows));
            for (int i = 0; i < rows.size(); i++) {
                if (scores != null && i < scores.size() && scores.get(i) != null) {
                    matched.add(rows.get(i));
                }
            }
            if (rows.size() < batch) {
                break;
            }
        }
        int from = Math.min(skip, matched.size());
        int to = Math.min(from + pageSize, matched.size());
        List<Equip> pageRows = new ArrayList<>(matched.subList(from, to));
        return new RealtimePage(present(pageRows), sat(total), page, pageSize, exact);
    }

    private long[] stateHits(Scope scope, String tenantId, long structural) {
        if (canUseRedisCount(scope)) {
            return new long[]{
                    cardOf(intersectKeys(tenantId, EquipRealtimeRedisKeys.online(tenantId), scope)),
                    cardOf(intersectKeys(tenantId, EquipRealtimeRedisKeys.runUi(tenantId), scope)),
                    cardOf(intersectKeys(tenantId, EquipRealtimeRedisKeys.stopUi(tenantId), scope)),
                    cardOf(intersectKeys(tenantId, EquipRealtimeRedisKeys.alarmUi(tenantId), scope))
            };
        }
        if (structural <= EquipRealtimeIndexRules.MEMBER_IN_LIMIT) {
            List<String> codes = scope.selfCode != null
                    ? List.of(scope.selfCode)
                    : equipService.listRealtimeSelfCodes(scope.toSql(), EquipRealtimeIndexRules.MEMBER_IN_LIMIT);
            return hitsOf(tenantId, codes);
        }
        return cachedLargeHits(scope, tenantId);
    }

    private long[] cachedLargeHits(Scope scope, String tenantId) {
        String key = EquipRealtimeRedisKeys.countCache(tenantId, digest(scope) + ":kpi");
        String cached = stringRedisTemplate.opsForValue().get(key);
        if (StringUtils.hasText(cached)) {
            String[] parts = cached.split(",");
            if (parts.length == 4) {
                return new long[]{parseLong(parts[0]), parseLong(parts[1]), parseLong(parts[2]), parseLong(parts[3])};
            }
        }
        long[] hits = new long[4];
        String cursor = null;
        while (true) {
            List<Equip> rows = equipService.scanRealtimeScope(scope.toSql(), cursor, 500);
            if (rows.isEmpty()) {
                break;
            }
            cursor = rows.get(rows.size() - 1).getId();
            List<String> codes = selfCodes(rows);
            hits[0] += countMembers(EquipRealtimeRedisKeys.online(tenantId), codes);
            hits[1] += countMembers(EquipRealtimeRedisKeys.runUi(tenantId), codes);
            hits[2] += countMembers(EquipRealtimeRedisKeys.stopUi(tenantId), codes);
            hits[3] += countMembers(EquipRealtimeRedisKeys.alarmUi(tenantId), codes);
            if (rows.size() < 500) {
                break;
            }
        }
        stringRedisTemplate.opsForValue().set(
                key,
                hits[0] + "," + hits[1] + "," + hits[2] + "," + hits[3],
                EquipRealtimeIndexRules.COUNT_CACHE_SECONDS,
                TimeUnit.SECONDS);
        return hits;
    }

    private long[] hitsOf(String tenantId, List<String> codes) {
        return new long[]{
                countMembers(EquipRealtimeRedisKeys.online(tenantId), codes),
                countMembers(EquipRealtimeRedisKeys.runUi(tenantId), codes),
                countMembers(EquipRealtimeRedisKeys.stopUi(tenantId), codes),
                countMembers(EquipRealtimeRedisKeys.alarmUi(tenantId), codes)
        };
    }

    private long structuralCount(Scope scope, boolean cache) {
        if (!cache) {
            return equipService.countRealtimeScope(scope.toSql());
        }
        String key = EquipRealtimeRedisKeys.countCache(tenantId(), digest(scope) + ":n");
        String cached = stringRedisTemplate.opsForValue().get(key);
        if (StringUtils.hasText(cached)) {
            return parseLong(cached);
        }
        long count = equipService.countRealtimeScope(scope.toSql());
        stringRedisTemplate.opsForValue().set(key, Long.toString(count), EquipRealtimeIndexRules.COUNT_CACHE_SECONDS, TimeUnit.SECONDS);
        return count;
    }

    private boolean canUseRedisCount(Scope scope) {
        if (scope.name != null || scope.selfCode != null) {
            return false;
        }
        return scope.useWorkshopZset || scope.workshopCodes == null;
    }

    private List<String> intersectKeys(String tenantId, String stateKey, Scope scope) {
        List<String> keys = new ArrayList<>(3);
        keys.add(stateKey);
        if (scope.useWorkshopZset && StringUtils.hasText(scope.workshopZset)) {
            keys.add(EquipRealtimeRedisKeys.workshop(tenantId, scope.workshopZset));
        }
        if (StringUtils.hasText(scope.type)) {
            keys.add(EquipRealtimeRedisKeys.type(tenantId, scope.type));
        }
        return keys;
    }

    private long cardOf(List<String> keys) {
        Long value = EquipRealtimeRedisLua.executeIntercard(stringRedisTemplate, keys);
        return value == null ? 0 : value;
    }

    private long card(String key) {
        Long value = stringRedisTemplate.opsForZSet().zCard(key);
        return value == null ? 0 : value;
    }

    private boolean member(String key, String selfCode) {
        if (!StringUtils.hasText(selfCode)) {
            return false;
        }
        return stringRedisTemplate.opsForZSet().score(key, selfCode) != null;
    }

    private int countMembers(String key, List<String> selfCodes) {
        if (CollectionUtils.isEmpty(selfCodes)) {
            return 0;
        }
        int hits = 0;
        for (int i = 0; i < selfCodes.size(); i += 500) {
            List<String> part = selfCodes.subList(i, Math.min(i + 500, selfCodes.size()));
            List<Double> scores = scores(key, part);
            if (scores == null) {
                continue;
            }
            for (Double score : scores) {
                if (score != null) {
                    hits++;
                }
            }
        }
        return hits;
    }

    private List<Double> scores(String key, List<String> selfCodes) {
        if (CollectionUtils.isEmpty(selfCodes)) {
            return List.of();
        }
        return stringRedisTemplate.opsForZSet().score(key, selfCodes.toArray());
    }

    private List<EquipDto> present(List<Equip> rows) {
        List<EquipDto> dtos = Equip.covert(rows);
        fillProductAndWorkshop(dtos);
        overlay(dtos);
        return dtos;
    }

    private void fillProductAndWorkshop(List<EquipDto> records) {
        if (CollectionUtils.isEmpty(records)) {
            return;
        }
        List<String> productCodes = records.stream().map(EquipDto::getType).filter(StringUtils::hasText).distinct().toList();
        Map<String, String> codeToName = new HashMap<>();
        Map<String, String> codeToImage = new HashMap<>();
        if (!productCodes.isEmpty()) {
            List<Product> products = productService.getByCode(productCodes);
            if (!CollectionUtils.isEmpty(products)) {
                for (Product product : products) {
                    codeToName.put(product.getCode(), product.getName());
                    if (StringUtils.hasText(product.getImageUrl())) {
                        codeToImage.put(product.getCode(), product.getImageUrl());
                    }
                }
            }
        }
        List<String> workshopCodes = records.stream().map(EquipDto::getWorkshopCode).filter(StringUtils::hasText).distinct().toList();
        Map<String, WorkshopTreeNode> workshopByCode = new HashMap<>();
        if (!workshopCodes.isEmpty()) {
            List<WorkshopTreeNode> nodes = Workshop.covert(workshopService.queryByCodes(workshopCodes));
            if (!CollectionUtils.isEmpty(nodes)) {
                for (WorkshopTreeNode node : nodes) {
                    workshopByCode.put(node.getSelfCode(), node);
                }
            }
        }
        for (EquipDto dto : records) {
            if (StringUtils.hasText(dto.getType())) {
                dto.setTypeDesc(codeToName.get(dto.getType()));
                dto.setProductImage(codeToImage.get(dto.getType()));
            }
            if (StringUtils.hasText(dto.getWorkshopCode())) {
                dto.setWorkshop(workshopByCode.get(dto.getWorkshopCode()));
            }
        }
    }

    private void overlay(List<EquipDto> records) {
        if (CollectionUtils.isEmpty(records)) {
            return;
        }
        for (EquipDto dto : records) {
            dto.setConfig(null);
            dto.setControls(null);
            EquipRealtime realtime = StringUtils.hasText(dto.getSelfCode()) ? equipRealtimeManager.get(dto.getSelfCode()) : null;
            if (realtime == null) {
                dto.setAttrs(new ArrayList<>());
                dto.setAttrTotal(0);
                dto.setAlarmTexts(null);
                continue;
            }
            if (realtime.getOnlineState() != null) {
                dto.setOnlineState(realtime.getOnlineState());
            }
            if (realtime.getRunState() != null) {
                dto.setRunState(realtime.getRunState());
            }
            if (realtime.getAlarmState() != null) {
                dto.setAlarmState(realtime.getAlarmState());
            }
            dto.setOnlineChangeTime(realtime.getOnlineChangeTime());
            dto.setRunChangeTime(realtime.getRunChangeTime());
            dto.setAlarmChangeTime(realtime.getAlarmChangeTime());
            dto.setAlarmTexts(trimAlarms(realtime.getAlarmTexts()));
            List<EquipAttrRealtime> all = realtime.getEquipAttrRealtimes();
            int total = all == null ? 0 : all.size();
            dto.setAttrTotal(total);
            dto.setAttrs(previewAttrs(all, total));
        }
    }

    private List<EquipAttr> previewAttrs(List<EquipAttrRealtime> all, int total) {
        List<EquipAttr> attrs = new ArrayList<>();
        int limit = Math.min(EquipRealtimeIndexRules.ATTR_PREVIEW, total);
        for (int i = 0; i < limit; i++) {
            EquipAttrRealtime source = all.get(i);
            EquipAttr attr = new EquipAttr();
            attr.setName(source.getName());
            attr.setValue(source.getValue());
            attr.setUnit(source.getUnit());
            attr.setMap(source.getMap());
            attrs.add(attr);
        }
        return attrs;
    }

    private List<String> trimAlarms(List<String> alarmTexts) {
        if (CollectionUtils.isEmpty(alarmTexts)) {
            return null;
        }
        int limit = Math.min(EquipRealtimeIndexRules.ALARM_TEXT_MAX, alarmTexts.size());
        return new ArrayList<>(alarmTexts.subList(0, limit));
    }

    private Scope resolve(String workshopCode, Boolean cascade, String name, String selfCode, String type, List<String> authorized) {
        Scope scope = new Scope();
        scope.name = blank(name);
        scope.selfCode = blank(selfCode);
        scope.type = blank(type);
        String selected = blank(workshopCode);
        boolean cascadeOn = Boolean.TRUE.equals(cascade);
        Set<String> authorizedSet = authorized == null ? null : new HashSet<>(authorized);
        WorkshopChainCache.Chain chain = workshopChainCache.get();
        if (selected != null) {
            List<String> subtree = cascadeOn ? chain.subtreeSelfCodes(selected) : List.of(selected);
            scope.workshopCodes = intersect(subtree, authorizedSet);
            scope.useWorkshopZset = cascadeOn && (authorizedSet == null || chain.subtreeCovered(selected, authorizedSet));
            scope.workshopZset = scope.useWorkshopZset ? selected : null;
            if (!scope.useWorkshopZset && scope.workshopCodes != null && scope.workshopCodes.isEmpty()) {
                scope.empty = true;
            }
        } else if (authorizedSet == null) {
            scope.workshopCodes = null;
            scope.useWorkshopZset = false;
        } else {
            String root = chain.soleCoveredRoot(authorizedSet);
            if (root != null) {
                scope.useWorkshopZset = true;
                scope.workshopZset = root;
                scope.workshopCodes = chain.subtreeSelfCodes(root);
            } else {
                scope.useWorkshopZset = false;
                scope.workshopCodes = authorized;
                scope.empty = authorized.isEmpty();
            }
        }
        return scope;
    }

    private List<String> intersect(List<String> codes, Set<String> authorized) {
        if (authorized == null) {
            return codes;
        }
        List<String> hit = new ArrayList<>();
        for (String code : codes) {
            if (authorized.contains(code)) {
                hit.add(code);
            }
        }
        return hit;
    }

    private String stateKey(String tenantId, String state) {
        return switch (state) {
            case "online" -> EquipRealtimeRedisKeys.online(tenantId);
            case "offline" -> EquipRealtimeRedisKeys.offline(tenantId);
            case "run" -> EquipRealtimeRedisKeys.runUi(tenantId);
            case "stop" -> EquipRealtimeRedisKeys.stopUi(tenantId);
            case "alarm" -> EquipRealtimeRedisKeys.alarmUi(tenantId);
            default -> EquipRealtimeRedisKeys.online(tenantId);
        };
    }

    private String normalizeState(String state) {
        if (!StringUtils.hasText(state)) {
            return null;
        }
        return switch (state.trim()) {
            case "online", "offline", "run", "stop", "alarm" -> state.trim();
            default -> null;
        };
    }

    private String digest(Scope scope) {
        String raw = String.valueOf(scope.name) + '\n'
                + String.valueOf(scope.type) + '\n'
                + String.valueOf(scope.workshopZset) + '\n'
                + String.valueOf(scope.useWorkshopZset) + '\n'
                + String.valueOf(scope.workshopCodes);
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(raw.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(hash);
        } catch (NoSuchAlgorithmException ex) {
            return Integer.toHexString(raw.hashCode());
        }
    }

    private List<String> selfCodes(List<Equip> rows) {
        List<String> codes = new ArrayList<>(rows.size());
        for (Equip row : rows) {
            codes.add(row.getSelfCode());
        }
        return codes;
    }

    private String tenantId() {
        return UserContext.getTenant().getTenantId();
    }

    private String blank(String value) {
        return StringUtils.hasText(value) ? value.trim() : null;
    }

    private int sat(long value) {
        if (value <= 0) {
            return 0;
        }
        if (value > Integer.MAX_VALUE) {
            return Integer.MAX_VALUE;
        }
        return (int) value;
    }

    private long parseLong(String value) {
        try {
            return Long.parseLong(value);
        } catch (NumberFormatException ex) {
            return 0;
        }
    }

    @Getter
    public static final class RealtimePage {
        private final List<EquipDto> records;
        private final int total;
        private final int page;
        private final int pageSize;
        private final boolean totalExact;

        public RealtimePage(List<EquipDto> records, int total, int page, int pageSize, boolean totalExact) {
            this.records = records;
            this.total = total;
            this.page = page;
            this.pageSize = pageSize;
            this.totalExact = totalExact;
        }
    }

    private static final class Scope {
        private String name;
        private String selfCode;
        private String type;
        private List<String> workshopCodes;
        private boolean useWorkshopZset;
        private String workshopZset;
        private boolean empty;

        private EquipRealtimeScopeQuery toSql() {
            return new EquipRealtimeScopeQuery()
                    .setName(name)
                    .setSelfCode(selfCode)
                    .setType(type)
                    .setWorkshopCodes(workshopCodes);
        }
    }
}
