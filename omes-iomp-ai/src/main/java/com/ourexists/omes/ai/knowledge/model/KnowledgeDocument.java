package com.ourexists.omes.ai.knowledge.model;

import lombok.Getter;
import lombok.Setter;

@Getter
@Setter
public class KnowledgeDocument {

    private String id;

    private String title;

    private String category;

    private String source;

    private int chunkCount;

    private long createdAt;

    private String preview;
}
