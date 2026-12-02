package com.ourexists.omes.ai.knowledge.model;

import lombok.Getter;
import lombok.Setter;

@Getter
@Setter
public class KnowledgeHit {

    private String docId;

    private String title;

    private String text;

    private double score;
}
