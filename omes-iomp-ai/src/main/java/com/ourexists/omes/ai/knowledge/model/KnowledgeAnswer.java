package com.ourexists.omes.ai.knowledge.model;

import lombok.Getter;
import lombok.Setter;

import java.util.ArrayList;
import java.util.List;

@Getter
@Setter
public class KnowledgeAnswer {

    private String answer = "";

    private List<KnowledgeHit> references = new ArrayList<>();
}
