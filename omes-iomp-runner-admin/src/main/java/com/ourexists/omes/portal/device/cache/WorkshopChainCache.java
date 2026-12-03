package com.ourexists.omes.portal.device.cache;

import com.ourexists.omes.device.pojo.Workshop;
import com.ourexists.omes.device.service.WorkshopChangeListener;
import com.ourexists.omes.device.service.WorkshopService;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 场景是百级，门户内存放一份全量，用来算上级链和子树。场景保存后整表失效。
 */
@Component
public class WorkshopChainCache implements WorkshopChangeListener {

    @Autowired
    private WorkshopService workshopService;

    private volatile Chain chain;

    public Chain get() {
        Chain local = chain;
        if (local != null) {
            return local;
        }
        synchronized (this) {
            if (chain == null) {
                chain = Chain.of(workshopService.list());
            }
            return chain;
        }
    }

    @Override
    public void onWorkshopChanged() {
        chain = null;
    }

    public static final class Chain {

        private final List<Node> nodes;
        private final Map<String, String> codeBySelf;
        private final Map<String, Node> byCode;

        private Chain(List<Node> nodes, Map<String, String> codeBySelf, Map<String, Node> byCode) {
            this.nodes = nodes;
            this.codeBySelf = codeBySelf;
            this.byCode = byCode;
        }

        static Chain of(List<Workshop> workshops) {
            List<Node> nodes = new ArrayList<>();
            Map<String, String> codeBySelf = new HashMap<>();
            Map<String, Node> byCode = new HashMap<>();
            if (workshops != null) {
                for (Workshop workshop : workshops) {
                    if (workshop == null || !StringUtils.hasText(workshop.getSelfCode())) {
                        continue;
                    }
                    Node node = new Node(workshop.getSelfCode(), workshop.getCode(), workshop.getPcode());
                    nodes.add(node);
                    codeBySelf.put(node.selfCode, node.code);
                    if (StringUtils.hasText(node.code)) {
                        byCode.putIfAbsent(node.code, node);
                    }
                }
            }
            return new Chain(nodes, codeBySelf, byCode);
        }

        /**
         * 设备自己的场景，以及 code 是该场景 code 前缀的上级。口径与 likeRight 相同。
         */
        public List<String> ancestorSelfCodes(String workshopSelfCode) {
            if (!StringUtils.hasText(workshopSelfCode)) {
                return List.of();
            }
            String code = codeBySelf.get(workshopSelfCode);
            if (!StringUtils.hasText(code)) {
                return List.of(workshopSelfCode);
            }
            List<String> ancestors = new ArrayList<>();
            for (Node node : nodes) {
                if (StringUtils.hasText(node.code) && code.startsWith(node.code)) {
                    ancestors.add(node.selfCode);
                }
            }
            if (ancestors.isEmpty()) {
                ancestors.add(workshopSelfCode);
            }
            return ancestors;
        }

        public List<String> subtreeSelfCodes(String workshopSelfCode) {
            if (!StringUtils.hasText(workshopSelfCode)) {
                return List.of();
            }
            String code = codeBySelf.get(workshopSelfCode);
            if (!StringUtils.hasText(code)) {
                return List.of(workshopSelfCode);
            }
            List<String> subtree = new ArrayList<>();
            for (Node node : nodes) {
                if (StringUtils.hasText(node.code) && node.code.startsWith(code)) {
                    subtree.add(node.selfCode);
                }
            }
            if (subtree.isEmpty()) {
                subtree.add(workshopSelfCode);
            }
            return subtree;
        }

        public boolean subtreeCovered(String workshopSelfCode, Set<String> authorized) {
            if (authorized == null || !StringUtils.hasText(workshopSelfCode)) {
                return false;
            }
            for (String selfCode : subtreeSelfCodes(workshopSelfCode)) {
                if (!authorized.contains(selfCode)) {
                    return false;
                }
            }
            return true;
        }

        /**
         * 授权集合恰好等于某一个节点的整棵子树时，返回该节点，KPI 可以用它的 z_ws。
         */
        public String soleCoveredRoot(Set<String> authorized) {
            if (authorized == null || authorized.isEmpty()) {
                return null;
            }
            List<Node> roots = new ArrayList<>();
            for (Node node : nodes) {
                if (!authorized.contains(node.selfCode)) {
                    continue;
                }
                Node parent = StringUtils.hasText(node.pcode) ? byCode.get(node.pcode) : null;
                if (parent != null && authorized.contains(parent.selfCode)) {
                    continue;
                }
                roots.add(node);
            }
            if (roots.size() != 1) {
                return null;
            }
            String root = roots.get(0).selfCode;
            if (!subtreeCovered(root, authorized)) {
                return null;
            }
            if (new HashSet<>(subtreeSelfCodes(root)).size() != authorized.size()) {
                return null;
            }
            return root;
        }
    }

    private static final class Node {
        private final String selfCode;
        private final String code;
        private final String pcode;

        private Node(String selfCode, String code, String pcode) {
            this.selfCode = selfCode;
            this.code = code;
            this.pcode = pcode;
        }
    }
}
