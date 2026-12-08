"""Repeatable synthetic dataset seeder for demonstration and evaluation.

All records inserted by this script are explicitly marked as synthetic
demonstration data (is_synthetic = 1) and must never be represented as
official institutional records.
"""

import argparse
from app.database.db import backup_database, db_session, init_db

SKILL_CATEGORIES = [
    {
        "slug": "ai-ml",
        "name": "Artificial Intelligence & Machine Learning",
        "parent_domain": "AI & Data",
        "description": "Supervised/unsupervised learning, deep neural networks, computer vision, and model evaluation.",
        "keywords": "machine learning,deep learning,neural networks,neural network,ai,artificial intelligence,computer vision,classification,clustering,ml,pattern recognition,reinforcement learning,predictive modeling",
    },
    {
        "slug": "genai-llm",
        "name": "Generative AI & Large Language Models",
        "parent_domain": "AI & Data",
        "description": "Transformer architectures, prompt engineering, RAG pipelines, vector search, and fine-tuning LLMs.",
        "keywords": "generative ai,genai,llm,llms,large language model,rag,retrieval augmented generation,prompt engineering,transformers,embeddings,nlp,natural language processing,information retrieval,text mining,chatbot,agentic ai",
    },
    {
        "slug": "data-eng",
        "name": "Data Engineering & Big Data Analytics",
        "parent_domain": "AI & Data",
        "description": "Relational databases, data warehousing, ETL pipelines, Spark, NoSQL, and statistical data visualization.",
        "keywords": "database,dbms,sql,data engineering,big data,analytics,data analysis,data mining,data visualization,warehouse,etl,nosql,spark,data science,python programming,pandas,numpy",
    },
    {
        "slug": "cloud-devops",
        "name": "Cloud Computing & DevOps",
        "parent_domain": "Systems & Cloud",
        "description": "Cloud architecture, containerization with Docker/Kubernetes, CI/CD automation, and cloud-native deployment.",
        "keywords": "cloud,aws,azure,gcp,devops,docker,kubernetes,ci/cd,containers,serverless,infrastructure,mlops",
    },
    {
        "slug": "cybersecurity",
        "name": "Cybersecurity & Network Defense",
        "parent_domain": "Systems & Cloud",
        "description": "Cryptography, network security, zero-trust architectures, ethical hacking, and secure web systems.",
        "keywords": "cybersecurity,security,cryptography,network security,ethical hacking,zero trust,malware,vulnerability,forensics",
    },
    {
        "slug": "distributed-systems",
        "name": "Distributed & High-Performance Systems",
        "parent_domain": "Systems & Cloud",
        "description": "Operating systems internals, computer networks, consensus protocols, parallel computing, and microservices.",
        "keywords": "operating systems,os,computer networks,distributed systems,parallel computing,concurrency,microservices,linux,networking",
    },
    {
        "slug": "fullstack-web",
        "name": "Full-Stack Web & Mobile Development",
        "parent_domain": "Software & Web",
        "description": "Modern JavaScript frameworks, REST/GraphQL APIs, responsive UI/UX, and mobile application engineering.",
        "keywords": "web development,react,javascript,full stack,rest api,frontend,backend,mobile app,flutter,html,css,ui/ux",
    },
    {
        "slug": "software-qa",
        "name": "Software Engineering & Quality Testing",
        "parent_domain": "Software & Web",
        "description": "Agile software architecture, automated unit/integration testing, TDD, code quality, and DevSecOps.",
        "keywords": "software engineering,testing,qa,quality assurance,agile,design patterns,tdd,pytest,selenium,verification,data structures,algorithms,object oriented",
    },
    {
        "slug": "iot-embedded",
        "name": "IoT, Edge Computing & Embedded Systems",
        "parent_domain": "Hardware & Academic",
        "description": "Microcontrollers, sensor networks, MQTT, edge AI/TinyML, and real-time embedded firmware.",
        "keywords": "iot,internet of things,embedded,microcontroller,sensor,edge computing,tinyml,robotics,hardware,arduino,raspberry pi",
    },
    {
        "slug": "pedagogy-obe",
        "name": "Academic Pedagogy & Outcome-Based Education",
        "parent_domain": "Hardware & Academic",
        "description": "Outcome-Based Education (OBE), Bloom's taxonomy, rubric design, active learning, and research methodology.",
        "keywords": "pedagogy,obe,outcome based education,bloom,curriculum,assessment,research methodology,teaching,nba,naac",
    },
]

SUBJECTS = [
    ("CS301", "Machine Learning", "CSE", "ai-ml"),
    ("CS302", "Deep Learning & Neural Networks", "AI & DS", "ai-ml"),
    ("CS401", "Natural Language Processing", "AI & DS", "genai-llm"),
    ("CS204", "Database Management Systems", "CSE", "data-eng"),
    ("DS305", "Big Data Analytics", "AI & DS", "data-eng"),
    ("CS310", "Cloud Computing", "IT", "cloud-devops"),
    ("IT402", "DevOps & Containerization", "IT", "cloud-devops"),
    ("CY301", "Cryptography & Network Security", "Cybersecurity", "cybersecurity"),
    ("CY404", "Ethical Hacking & Cyber Forensics", "Cybersecurity", "cybersecurity"),
    ("CS205", "Operating Systems", "CSE", "distributed-systems"),
    ("CS206", "Computer Networks", "CSE", "distributed-systems"),
    ("IT301", "Full-Stack Web Technologies", "IT", "fullstack-web"),
    ("CS304", "Software Engineering & Testing", "CSE", "software-qa"),
    ("EC302", "Internet of Things & Sensors", "ECE", "iot-embedded"),
    ("EC305", "Embedded Systems Design", "ECE", "iot-embedded"),
    ("HS201", "Engineering Pedagogy & Research Methods", "Academic Cell", "pedagogy-obe"),
]

RESEARCH_INTERESTS = [
    ("Explainable AI & Computer Vision", "ai-ml"),
    ("Reinforcement Learning", "ai-ml"),
    ("Retrieval-Augmented Generation (RAG) & LLMs", "genai-llm"),
    ("Multimodal Generative AI", "genai-llm"),
    ("Streaming Data Pipelines & Lakehouses", "data-eng"),
    ("Graph Databases & Knowledge Graphs", "data-eng"),
    ("Kubernetes & Serverless MLOps", "cloud-devops"),
    ("Cloud-Native Infrastructure Automation", "cloud-devops"),
    ("Zero-Trust Network Security", "cybersecurity"),
    ("AI-Assisted Threat Detection", "cybersecurity"),
    ("Distributed Consensus & Edge Offloading", "distributed-systems"),
    ("Progressive Web Apps & Accessibility", "fullstack-web"),
    ("Automated Software Verification & Mutation Testing", "software-qa"),
    ("TinyML on Low-Power IoT Nodes", "iot-embedded"),
    ("Smart Healthcare Sensor Networks", "iot-embedded"),
    ("Outcome-Based Curriculum & AI-Assisted Assessment", "pedagogy-obe"),
]

# 12 Synthetic Faculty Members covering broad, limited, cross-domain, and emerging-tech profiles
SYNTHETIC_FACULTY = [
    {
        "faculty_code": "SYN-FAC-001",
        "name": "Dr. Aarav Mehta (Synthetic)",
        "email": "aarav.mehta@synthetic.edu",
        "department": "CSE",
        "designation": "Professor",
        "subjects": ["Machine Learning", "Database Management Systems"],
        "research_interests": [
            "Explainable AI & Computer Vision",
            "Retrieval-Augmented Generation (RAG) & LLMs",
        ],
    },
    {
        "faculty_code": "SYN-FAC-002",
        "name": "Prof. Priya Nair (Synthetic)",
        "email": "priya.nair@synthetic.edu",
        "department": "IT",
        "designation": "Associate Professor",
        "subjects": ["Full-Stack Web Technologies", "Cloud Computing"],
        "research_interests": [
            "Progressive Web Apps & Accessibility",
            "Cloud-Native Infrastructure Automation",
        ],
    },
    {
        "faculty_code": "SYN-FAC-003",
        "name": "Dr. Rohan Kulkarni (Synthetic)",
        "email": "rohan.kulkarni@synthetic.edu",
        "department": "AI & DS",
        "designation": "Assistant Professor",
        "subjects": ["Deep Learning & Neural Networks", "Big Data Analytics"],
        "research_interests": [
            "Multimodal Generative AI",
            "Kubernetes & Serverless MLOps",
        ],
    },
    {
        "faculty_code": "SYN-FAC-004",
        "name": "Ms. Sneha Iyer (Synthetic)",
        "email": "sneha.iyer@synthetic.edu",
        "department": "CSE",
        "designation": "Assistant Professor",
        "subjects": ["Software Engineering & Testing", "Full-Stack Web Technologies"],
        "research_interests": [
            "Automated Software Verification & Mutation Testing",
            "Outcome-Based Curriculum & AI-Assisted Assessment",
        ],
    },
    {
        "faculty_code": "SYN-FAC-005",
        "name": "Mr. Vikram Deshmukh (Synthetic)",
        "email": "vikram.deshmukh@synthetic.edu",
        "department": "Cybersecurity",
        "designation": "Assistant Professor",
        "subjects": [
            "Cryptography & Network Security",
            "Ethical Hacking & Cyber Forensics",
        ],
        "research_interests": [
            "Zero-Trust Network Security",
            "AI-Assisted Threat Detection",
        ],
    },
    {
        # Research interest (GenAI & LLMs) unrelated to teaching (DBMS, OS)
        "faculty_code": "SYN-FAC-006",
        "name": "Dr. Ananya Chatterjee (Synthetic)",
        "email": "ananya.chatterjee@synthetic.edu",
        "department": "CSE",
        "designation": "Associate Professor",
        "subjects": ["Database Management Systems", "Operating Systems"],
        "research_interests": [
            "Retrieval-Augmented Generation (RAG) & LLMs",
            "Graph Databases & Knowledge Graphs",
        ],
    },
    {
        # Research interest (TinyML / IoT) unrelated to teaching (Computer Networks, OS)
        "faculty_code": "SYN-FAC-007",
        "name": "Prof. Karthik Subramanian (Synthetic)",
        "email": "karthik.subramanian@synthetic.edu",
        "department": "ECE",
        "designation": "Associate Professor",
        "subjects": ["Computer Networks", "Operating Systems"],
        "research_interests": [
            "TinyML on Low-Power IoT Nodes",
            "Distributed Consensus & Edge Offloading",
        ],
    },
    {
        # Research interest (Cybersecurity) outside core Software Engineering teaching
        "faculty_code": "SYN-FAC-008",
        "name": "Dr. Neha Joshi (Synthetic)",
        "email": "neha.joshi@synthetic.edu",
        "department": "IT",
        "designation": "Professor",
        "subjects": ["Software Engineering & Testing", "DevOps & Containerization"],
        "research_interests": [
            "Zero-Trust Network Security",
            "Automated Software Verification & Mutation Testing",
        ],
    },
    {
        "faculty_code": "SYN-FAC-009",
        "name": "Dr. Siddharth Verma (Synthetic)",
        "email": "siddharth.verma@synthetic.edu",
        "department": "AI & DS",
        "designation": "Professor",
        "subjects": ["Natural Language Processing", "Machine Learning"],
        "research_interests": [
            "Multimodal Generative AI",
            "Explainable AI & Computer Vision",
        ],
    },
    {
        "faculty_code": "SYN-FAC-010",
        "name": "Prof. Meera Krishnan (Synthetic)",
        "email": "meera.krishnan@synthetic.edu",
        "department": "ECE",
        "designation": "Assistant Professor",
        "subjects": ["Internet of Things & Sensors", "Embedded Systems Design"],
        "research_interests": [
            "Smart Healthcare Sensor Networks",
            "TinyML on Low-Power IoT Nodes",
        ],
    },
    {
        "faculty_code": "SYN-FAC-011",
        "name": "Dr. Arjun Malhotra (Synthetic)",
        "email": "arjun.malhotra@synthetic.edu",
        "department": "IT",
        "designation": "Associate Professor",
        "subjects": ["Cloud Computing", "Big Data Analytics"],
        "research_interests": [
            "Streaming Data Pipelines & Lakehouses",
            "Kubernetes & Serverless MLOps",
        ],
    },
    {
        "faculty_code": "SYN-FAC-012",
        "name": "Prof. Kavita Rao (Synthetic)",
        "email": "kavita.rao@synthetic.edu",
        "department": "CSE",
        "designation": "Professor",
        "subjects": [
            "Engineering Pedagogy & Research Methods",
            "Database Management Systems",
        ],
        "research_interests": [
            "Outcome-Based Curriculum & AI-Assisted Assessment",
            "Reinforcement Learning",
        ],
    },
]

# 24 Synthetic FDP Programs across all 10 skill categories
SYNTHETIC_FDPS = [
    {
        "fdp_code": "SYN-FDP-001",
        "title": "Applied Machine Learning and Deep Neural Architectures",
        "description": "Hands-on faculty development workshop covering supervised learning pipelines, convolutional neural networks, regularization, and model evaluation metrics.",
        "primary_category": "ai-ml",
        "extra_categories": [("data-eng", 0.5)],
        "organizer": "AICTE-ATAL Academy (Synthetic)",
        "start_date": "2025-07-14",
        "end_date": "2025-07-18",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "scikit-learn, PyTorch, CNNs, gradient boosting, feature engineering, cross-validation",
    },
    {
        "fdp_code": "SYN-FDP-002",
        "title": "Explainable AI and Computer Vision for Engineering Faculty",
        "description": "Deep dive into interpretable machine learning using SHAP, Grad-CAM, and vision transformers for industrial and medical imaging applications.",
        "primary_category": "ai-ml",
        "extra_categories": [("genai-llm", 0.5)],
        "organizer": "NPTEL-IIT Madras Cell (Synthetic)",
        "start_date": "2025-09-08",
        "end_date": "2025-09-12",
        "duration_hours": 30,
        "mode": "Hybrid",
        "topics": "SHAP, LIME, Grad-CAM, Vision Transformers, object detection, responsible AI",
    },
    {
        "fdp_code": "SYN-FDP-003",
        "title": "Reinforcement Learning and Autonomous Decision Systems",
        "description": "Theoretical foundations and practical lab sessions on Markov Decision Processes, Q-learning, PPO, and simulation environments.",
        "primary_category": "ai-ml",
        "extra_categories": [],
        "organizer": "NIT Surathkal FDP Cell (Synthetic)",
        "start_date": "2027-01-18",
        "end_date": "2027-01-22",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "MDP, Q-Learning, Deep Q-Networks, Policy Gradients, Gym environments",
    },
    {
        "fdp_code": "SYN-FDP-004",
        "title": "Generative AI, Prompt Engineering and RAG Systems",
        "description": "Practical FDP on building grounded Retrieval-Augmented Generation applications with sentence-transformer embeddings, ChromaDB vector databases, and open-weight LLMs.",
        "primary_category": "genai-llm",
        "extra_categories": [("ai-ml", 0.6)],
        "organizer": "AICTE-ATAL Academy (Synthetic)",
        "start_date": "2027-02-08",
        "end_date": "2027-02-12",
        "duration_hours": 32,
        "mode": "Online",
        "topics": "LLMs, embeddings, ChromaDB, RAG architecture, structured outputs, hallucination mitigation",
    },
    {
        "fdp_code": "SYN-FDP-005",
        "title": "Transformers, Multimodal LLMs and Parameter-Efficient Fine-Tuning",
        "description": "Explore attention mechanisms, LoRA/QLoRA fine-tuning, and multimodal text-vision reasoning models for academic research.",
        "primary_category": "genai-llm",
        "extra_categories": [("ai-ml", 0.7)],
        "organizer": "IIIT Hyderabad Outreach (Synthetic)",
        "start_date": "2027-03-15",
        "end_date": "2027-03-19",
        "duration_hours": 30,
        "mode": "Hybrid",
        "topics": "Transformers, self-attention, Hugging Face, LoRA, multimodal AI, evaluation",
    },
    {
        "fdp_code": "SYN-FDP-006",
        "title": "Modern Relational Databases, Query Optimization and NoSQL",
        "description": "Covers database normalization, indexing strategies, transaction isolation, SQLite/PostgreSQL tuning, and document/graph databases.",
        "primary_category": "data-eng",
        "extra_categories": [("software-qa", 0.4)],
        "organizer": "NIT Warangal Teaching Centre (Synthetic)",
        "start_date": "2025-06-16",
        "end_date": "2025-06-20",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "Normalization, B-Tree indexes, SQL optimization, ACID transactions, Neo4j, MongoDB",
    },
    {
        "fdp_code": "SYN-FDP-007",
        "title": "Big Data Pipelines, Lakehouse Architecture and Spark",
        "description": "End-to-end big data engineering with Apache Spark, Kafka streaming, Delta Lake, and analytical dashboards for large datasets.",
        "primary_category": "data-eng",
        "extra_categories": [("cloud-devops", 0.5)],
        "organizer": "IEEE Computer Society Chapter (Synthetic)",
        "start_date": "2025-11-10",
        "end_date": "2025-11-14",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "Apache Spark, Kafka, ETL pipelines, Data Lakehouse, PySpark, data quality",
    },
    {
        "fdp_code": "SYN-FDP-008",
        "title": "Knowledge Graphs and Graph Analytics for AI Applications",
        "description": "Designing ontology-driven knowledge graphs and integrating graph retrieval with modern data platforms.",
        "primary_category": "data-eng",
        "extra_categories": [("genai-llm", 0.5)],
        "organizer": "IIT Bombay Continuing Ed (Synthetic)",
        "start_date": "2027-04-05",
        "end_date": "2027-04-09",
        "duration_hours": 24,
        "mode": "Online",
        "topics": "Knowledge graphs, Cypher, entity linking, GraphRAG, RDF ontologies",
    },
    {
        "fdp_code": "SYN-FDP-009",
        "title": "Cloud-Native Architectures with Docker and Kubernetes",
        "description": "Containerizing microservices, Kubernetes orchestration, auto-scaling, health probes, and resilient cloud deployment workflows.",
        "primary_category": "cloud-devops",
        "extra_categories": [("distributed-systems", 0.6)],
        "organizer": "AICTE-ATAL Academy (Synthetic)",
        "start_date": "2025-08-18",
        "end_date": "2025-08-22",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "Docker, Kubernetes, Helm, container networking, health checks, cloud-native",
    },
    {
        "fdp_code": "SYN-FDP-010",
        "title": "MLOps and CI/CD Automation for AI Systems",
        "description": "Automating model training, experiment tracking, API serving with Gunicorn, and continuous integration pipelines.",
        "primary_category": "cloud-devops",
        "extra_categories": [("ai-ml", 0.6), ("software-qa", 0.5)],
        "organizer": "NPTEL-IIT Kanpur Cell (Synthetic)",
        "start_date": "2027-01-11",
        "end_date": "2027-01-15",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "GitHub Actions, MLflow, Gunicorn, model serving, CI/CD, observability",
    },
    {
        "fdp_code": "SYN-FDP-011",
        "title": "Zero-Trust Security and Cloud-Native Defense",
        "description": "Implementing zero-trust network access, API security, identity federation, and container vulnerability scanning.",
        "primary_category": "cybersecurity",
        "extra_categories": [("cloud-devops", 0.5)],
        "organizer": "C-DAC Cyber Training Wing (Synthetic)",
        "start_date": "2025-10-13",
        "end_date": "2025-10-17",
        "duration_hours": 30,
        "mode": "Hybrid",
        "topics": "Zero Trust, IAM, OAuth2, API security, OWASP Top 10, container scanning",
    },
    {
        "fdp_code": "SYN-FDP-012",
        "title": "Ethical Hacking, Penetration Testing and Cyber Forensics",
        "description": "Hands-on security auditing, packet capture analysis, web vulnerability assessment, and incident response labs.",
        "primary_category": "cybersecurity",
        "extra_categories": [("distributed-systems", 0.4)],
        "organizer": "NIT Trichy InfoSec Lab (Synthetic)",
        "start_date": "2026-02-23",
        "end_date": "2026-02-27",
        "duration_hours": 32,
        "mode": "Offline",
        "topics": "Penetration testing, Wireshark, SIEM, digital forensics, SQL injection defense",
    },
    {
        "fdp_code": "SYN-FDP-013",
        "title": "AI-Driven Threat Intelligence and Anomaly Detection",
        "description": "Applying machine learning models to intrusion detection logs, phishing classification, and automated SOC triage.",
        "primary_category": "cybersecurity",
        "extra_categories": [("ai-ml", 0.6)],
        "organizer": "IEEE Security Workshop (Synthetic)",
        "start_date": "2027-05-10",
        "end_date": "2027-05-14",
        "duration_hours": 24,
        "mode": "Online",
        "topics": "IDS, anomaly detection, log analytics, adversarial ML, SOC automation",
    },
    {
        "fdp_code": "SYN-FDP-014",
        "title": "Distributed Computing, Linux Internals and Microservices",
        "description": "Concurrency primitives, RPC/REST microservice patterns, fault tolerance, and Linux process scheduling.",
        "primary_category": "distributed-systems",
        "extra_categories": [("cloud-devops", 0.5)],
        "organizer": "IIT Roorkee QIP Centre (Synthetic)",
        "start_date": "2025-07-28",
        "end_date": "2025-08-01",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "Distributed consensus, Raft, Linux kernel, asynchronous I/O, microservices",
    },
    {
        "fdp_code": "SYN-FDP-015",
        "title": "Next-Gen Computer Networks, SDN and Edge Offloading",
        "description": "Software-defined networking, programmable data planes, 5G slicing, and low-latency edge task offloading.",
        "primary_category": "distributed-systems",
        "extra_categories": [("iot-embedded", 0.5)],
        "organizer": "NIT Calicut Network Lab (Synthetic)",
        "start_date": "2026-03-02",
        "end_date": "2026-03-06",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "SDN, Mininet, TCP congestion control, edge computing, network virtualization",
    },
    {
        "fdp_code": "SYN-FDP-016",
        "title": "Modern Full-Stack Engineering with React, Vite and Flask REST APIs",
        "description": "Building responsive accessible React applications with Tailwind CSS backed by clean RESTful Python Flask APIs.",
        "primary_category": "fullstack-web",
        "extra_categories": [("software-qa", 0.4)],
        "organizer": "CSI Academic Chapter (Synthetic)",
        "start_date": "2025-09-22",
        "end_date": "2025-09-26",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "React hooks, Vite, Tailwind CSS, Flask Blueprints, REST design, CORS",
    },
    {
        "fdp_code": "SYN-FDP-017",
        "title": "Accessible Web Design and Progressive Web Applications",
        "description": "WCAG accessibility standards, responsive layouts, client-side state management, and offline-capable PWAs.",
        "primary_category": "fullstack-web",
        "extra_categories": [("pedagogy-obe", 0.3)],
        "organizer": "ACM India Education Cell (Synthetic)",
        "start_date": "2027-04-19",
        "end_date": "2027-04-23",
        "duration_hours": 24,
        "mode": "Online",
        "topics": "WCAG 2.2, semantic HTML5, service workers, performance profiling, UI/UX",
    },
    {
        "fdp_code": "SYN-FDP-018",
        "title": "Automated Software Testing, TDD and Quality Assurance",
        "description": "Unit, integration, and API contract testing using pytest, mocking, code coverage, and mutation testing.",
        "primary_category": "software-qa",
        "extra_categories": [("fullstack-web", 0.4)],
        "organizer": "Infosys Campus Connect (Synthetic)",
        "start_date": "2025-10-27",
        "end_date": "2025-10-31",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "pytest, TDD, integration testing, API validation, static analysis, code reviews",
    },
    {
        "fdp_code": "SYN-FDP-019",
        "title": "Clean Software Architecture and Agile DevSecOps",
        "description": "Modular software architecture, SOLID principles, secure SDLC practices, and automated quality gates.",
        "primary_category": "software-qa",
        "extra_categories": [("cybersecurity", 0.4), ("cloud-devops", 0.4)],
        "organizer": "AICTE-ATAL Academy (Synthetic)",
        "start_date": "2027-06-07",
        "end_date": "2027-06-11",
        "duration_hours": 30,
        "mode": "Hybrid",
        "topics": "SOLID, layered architecture, DevSecOps, SAST, agile metrics",
    },
    {
        "fdp_code": "SYN-FDP-020",
        "title": "Industrial IoT, MQTT Protocols and Smart Sensor Networks",
        "description": "Designing reliable IoT sensor pipelines with ESP32, MQTT brokers, time-series storage, and telemetry dashboards.",
        "primary_category": "iot-embedded",
        "extra_categories": [("distributed-systems", 0.4)],
        "organizer": "IIT Madras IoT Consortium (Synthetic)",
        "start_date": "2025-12-01",
        "end_date": "2025-12-05",
        "duration_hours": 30,
        "mode": "Hybrid",
        "topics": "ESP32, MQTT, CoAP, LoRaWAN, sensor calibration, telemetry",
    },
    {
        "fdp_code": "SYN-FDP-021",
        "title": "TinyML and Edge AI Deployment on Microcontrollers",
        "description": "Quantizing neural network models and deploying real-time inference on ARM Cortex-M microcontrollers and edge boards.",
        "primary_category": "iot-embedded",
        "extra_categories": [("ai-ml", 0.6)],
        "organizer": "AICTE-ATAL Academy (Synthetic)",
        "start_date": "2027-05-24",
        "end_date": "2027-05-28",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "TinyML, TensorFlow Lite Micro, quantization, Edge Impulse, embedded C++",
    },
    {
        "fdp_code": "SYN-FDP-022",
        "title": "Outcome-Based Education (OBE), Bloom's Taxonomy and NBA/NAAC Readiness",
        "description": "Crafting CO-PO mappings, attainment rubrics, question paper moderation, and active classroom pedagogies.",
        "primary_category": "pedagogy-obe",
        "extra_categories": [],
        "organizer": "NITTTR Chennai (Synthetic)",
        "start_date": "2025-06-02",
        "end_date": "2025-06-06",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "OBE, CO-PO attainment, Bloom's taxonomy, rubric design, active learning",
    },
    {
        "fdp_code": "SYN-FDP-023",
        "title": "AI-Assisted Assessment and Research Methodology for Faculty",
        "description": "Ethical use of generative AI in curriculum design, literature synthesis, grant writing, and academic integrity.",
        "primary_category": "pedagogy-obe",
        "extra_categories": [("genai-llm", 0.5)],
        "organizer": "UGC-MMTTC Cell (Synthetic)",
        "start_date": "2027-07-05",
        "end_date": "2027-07-09",
        "duration_hours": 24,
        "mode": "Online",
        "topics": "Research design, IEEE/ACM publishing, AI in education, formative assessment",
    },
    {
        "fdp_code": "SYN-FDP-024",
        "title": "Agentic AI Workflows and Production LLM Evaluation",
        "description": "Building tool-using AI agents, structured JSON validation, retrieval benchmarking, and latency/cost optimization.",
        "primary_category": "genai-llm",
        "extra_categories": [("software-qa", 0.5)],
        "organizer": "IIIT Bangalore Faculty Academy (Synthetic)",
        "start_date": "2026-08-10",
        "end_date": "2026-08-14",
        "duration_hours": 30,
        "mode": "Online",
        "topics": "AI agents, RAG evaluation, JSON schemas, guardrails, Groq inference",
    },
]

# Varied attendance history demonstrating broad, limited, and cross-domain gaps
SYNTHETIC_ATTENDANCE = [
    # SYN-FAC-001 (Dr. Aarav Mehta): Broad coverage (AI/ML, GenAI, Data Eng, OBE)
    ("SYN-FAC-001", "SYN-FDP-001", "2025-07-18", "Certified", "SYN-CERT-0101"),
    ("SYN-FAC-001", "SYN-FDP-002", "2025-09-12", "Certified", "SYN-CERT-0102"),
    ("SYN-FAC-001", "SYN-FDP-024", "2026-08-14", "Completed", "SYN-CERT-0103"),
    ("SYN-FAC-001", "SYN-FDP-006", "2025-06-20", "Certified", "SYN-CERT-0104"),
    # SYN-FAC-002 (Prof. Priya Nair): Broad coverage (Full-stack + Cloud)
    ("SYN-FAC-002", "SYN-FDP-016", "2025-09-26", "Certified", "SYN-CERT-0201"),
    ("SYN-FAC-002", "SYN-FDP-009", "2025-08-22", "Certified", "SYN-CERT-0203"),
    ("SYN-FAC-002", "SYN-FDP-018", "2025-10-31", "Completed", "SYN-CERT-0202"),
    # SYN-FAC-003 (Dr. Rohan Kulkarni): Limited coverage (only 1 Data FDP; gaps in AI/ML, GenAI, Cloud/MLOps)
    ("SYN-FAC-003", "SYN-FDP-007", "2025-11-14", "Completed", "SYN-CERT-0301"),
    # SYN-FAC-004 (Ms. Sneha Iyer): Zero recorded FDPs (needs Testing, Full-Stack, Pedagogy)
    # SYN-FAC-005 (Mr. Vikram Deshmukh): Limited coverage (1 Cybersecurity FDP; needs Zero-Trust / AI Threat)
    ("SYN-FAC-005", "SYN-FDP-012", "2026-02-27", "Certified", "SYN-CERT-0501"),
    # SYN-FAC-006 (Dr. Ananya Chatterjee): Covered DBMS & OS, zero coverage in her GenAI research area!
    ("SYN-FAC-006", "SYN-FDP-006", "2025-06-20", "Certified", "SYN-CERT-0601"),
    ("SYN-FAC-006", "SYN-FDP-014", "2025-08-01", "Completed", "SYN-CERT-0602"),
    # SYN-FAC-007 (Prof. Karthik Subramanian): Covered Networks, zero coverage in IoT/TinyML research!
    ("SYN-FAC-007", "SYN-FDP-015", "2026-03-06", "Completed", "SYN-CERT-0701"),
    # SYN-FAC-008 (Dr. Neha Joshi): Covered Software Testing & DevOps, zero coverage in Zero-Trust Cybersecurity!
    ("SYN-FAC-008", "SYN-FDP-018", "2025-10-31", "Certified", "SYN-CERT-0801"),
    ("SYN-FAC-008", "SYN-FDP-009", "2025-08-22", "Completed", "SYN-CERT-0802"),
    # SYN-FAC-009 (Dr. Siddharth Verma): Covered GenAI, needs Explainable AI/ML
    ("SYN-FAC-009", "SYN-FDP-024", "2026-08-14", "Certified", "SYN-CERT-0901"),
    # SYN-FAC-010 (Prof. Meera Krishnan): Covered IoT Sensors, needs TinyML/Edge AI
    ("SYN-FAC-010", "SYN-FDP-020", "2025-12-05", "Completed", "SYN-CERT-1001"),
    # SYN-FAC-011 (Dr. Arjun Malhotra): Covered Cloud, needs Big Data & MLOps
    ("SYN-FAC-011", "SYN-FDP-009", "2025-08-22", "Certified", "SYN-CERT-1101"),
    # SYN-FAC-012 (Prof. Kavita Rao): Covered OBE, needs DBMS & AI/ML (Reinforcement Learning)
    ("SYN-FAC-012", "SYN-FDP-022", "2025-06-06", "Certified", "SYN-CERT-1201"),
]


def seed_taxonomy(db_path: str | None = None) -> dict[str, int]:
    """Ensure the predefined 10 technical skill categories exist (no synthetic data)."""
    with db_session(db_path) as conn:
        slug_to_id: dict[str, int] = {}
        for cat in SKILL_CATEGORIES:
            conn.execute(
                """
                INSERT INTO skill_categories (slug, name, parent_domain, description, keywords)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(slug) DO UPDATE SET
                    name = excluded.name,
                    parent_domain = excluded.parent_domain,
                    description = excluded.description,
                    keywords = excluded.keywords
                """,
                (
                    cat["slug"],
                    cat["name"],
                    cat["parent_domain"],
                    cat["description"],
                    cat["keywords"],
                ),
            )
            row = conn.execute(
                "SELECT id FROM skill_categories WHERE slug = ?", (cat["slug"],)
            ).fetchone()
            slug_to_id[cat["slug"]] = row["id"]
    return slug_to_id


def clear_synthetic_data(db_path: str | None = None) -> dict:
    """Create a backup first, then remove ONLY synthetic (is_synthetic=1) records."""
    backup_path = backup_database(db_path, reason="before_clear_synthetic")
    with db_session(db_path) as conn:
        syn_fac = conn.execute(
            "SELECT COUNT(*) FROM faculty WHERE is_synthetic = 1"
        ).fetchone()[0]
        syn_fdp = conn.execute(
            "SELECT COUNT(*) FROM fdps WHERE is_synthetic = 1"
        ).fetchone()[0]
        conn.execute(
            """
            DELETE FROM attendance
            WHERE faculty_id IN (SELECT id FROM faculty WHERE is_synthetic = 1)
               OR fdp_id IN (SELECT id FROM fdps WHERE is_synthetic = 1)
            """
        )
        conn.execute("DELETE FROM faculty WHERE is_synthetic = 1")
        conn.execute("DELETE FROM fdps WHERE is_synthetic = 1")
        remaining_fac = conn.execute("SELECT COUNT(*) FROM faculty").fetchone()[0]
        remaining_fdps = conn.execute("SELECT COUNT(*) FROM fdps").fetchone()[0]
    return {
        "backup_path": backup_path,
        "removed_synthetic_faculty": syn_fac,
        "removed_synthetic_fdps": syn_fdp,
        "remaining_real_faculty": remaining_fac,
        "remaining_real_fdps": remaining_fdps,
    }


def seed_database(db_path: str | None = None, reset: bool = False) -> dict[str, int]:
    """Seed the SQLite database idempotently with synthetic demonstration data."""
    if reset:
        backup_database(db_path, reason="before_seed_reset")
    init_db(db_path, seed_default_taxonomy=False)

    with db_session(db_path) as conn:
        if reset:
            conn.execute("DELETE FROM attendance;")
            conn.execute("DELETE FROM fdp_skill_categories;")
            conn.execute("DELETE FROM fdps;")
            conn.execute("DELETE FROM faculty_research_interests;")
            conn.execute("DELETE FROM faculty_subjects;")
            conn.execute("DELETE FROM research_interests;")
            conn.execute("DELETE FROM subjects;")
            conn.execute("DELETE FROM faculty;")
            conn.execute("DELETE FROM skill_categories;")

        # 1. Skill categories
        slug_to_id: dict[str, int] = {}
        for cat in SKILL_CATEGORIES:
            conn.execute(
                """
                INSERT INTO skill_categories (slug, name, parent_domain, description, keywords)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(slug) DO UPDATE SET
                    name = excluded.name,
                    parent_domain = excluded.parent_domain,
                    description = excluded.description,
                    keywords = excluded.keywords
                """,
                (
                    cat["slug"],
                    cat["name"],
                    cat["parent_domain"],
                    cat["description"],
                    cat["keywords"],
                ),
            )
            row = conn.execute(
                "SELECT id FROM skill_categories WHERE slug = ?", (cat["slug"],)
            ).fetchone()
            slug_to_id[cat["slug"]] = row["id"]

        # 2. Subjects
        subject_to_id: dict[str, int] = {}
        for code, name, dept, cat_slug in SUBJECTS:
            conn.execute(
                """
                INSERT INTO subjects (code, name, department, category_id)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    code = excluded.code,
                    department = excluded.department,
                    category_id = excluded.category_id
                """,
                (code, name, dept, slug_to_id[cat_slug]),
            )
            row = conn.execute(
                "SELECT id FROM subjects WHERE name = ?", (name,)
            ).fetchone()
            subject_to_id[name] = row["id"]

        # 3. Research interests
        interest_to_id: dict[str, int] = {}
        for name, cat_slug in RESEARCH_INTERESTS:
            conn.execute(
                """
                INSERT INTO research_interests (name, category_id)
                VALUES (?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    category_id = excluded.category_id
                """,
                (name, slug_to_id[cat_slug]),
            )
            row = conn.execute(
                "SELECT id FROM research_interests WHERE name = ?", (name,)
            ).fetchone()
            interest_to_id[name] = row["id"]

        # 4. Synthetic Faculty + Subject & Research Links
        faculty_to_id: dict[str, int] = {}
        for fac in SYNTHETIC_FACULTY:
            conn.execute(
                """
                INSERT INTO faculty (
                    faculty_code, name, email, department, designation,
                    source_type, is_synthetic
                )
                VALUES (?, ?, ?, ?, ?, 'synthetic_demo', 1)
                ON CONFLICT(faculty_code) DO UPDATE SET
                    name = excluded.name,
                    email = excluded.email,
                    department = excluded.department,
                    designation = excluded.designation,
                    source_type = 'synthetic_demo',
                    is_synthetic = 1,
                    updated_at = datetime('now')
                """,
                (
                    fac["faculty_code"],
                    fac["name"],
                    fac["email"],
                    fac["department"],
                    fac["designation"],
                ),
            )
            row = conn.execute(
                "SELECT id FROM faculty WHERE faculty_code = ?",
                (fac["faculty_code"],),
            ).fetchone()
            fac_id = row["id"]
            faculty_to_id[fac["faculty_code"]] = fac_id

            for subj_name in fac["subjects"]:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO faculty_subjects (faculty_id, subject_id)
                    VALUES (?, ?)
                    """,
                    (fac_id, subject_to_id[subj_name]),
                )

            for int_name in fac["research_interests"]:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO faculty_research_interests (faculty_id, research_interest_id)
                    VALUES (?, ?)
                    """,
                    (fac_id, interest_to_id[int_name]),
                )

        # 5. Synthetic FDPs + Category mappings
        fdp_to_id: dict[str, int] = {}
        for fdp in SYNTHETIC_FDPS:
            primary_cat_id = slug_to_id[fdp["primary_category"]]
            conn.execute(
                """
                INSERT INTO fdps (
                    fdp_code, title, description, primary_category_id,
                    organizer, start_date, end_date, duration_hours,
                    mode, topics, source_type, is_synthetic
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'synthetic_demo', 1)
                ON CONFLICT(fdp_code) DO UPDATE SET
                    title = excluded.title,
                    description = excluded.description,
                    primary_category_id = excluded.primary_category_id,
                    organizer = excluded.organizer,
                    start_date = excluded.start_date,
                    end_date = excluded.end_date,
                    duration_hours = excluded.duration_hours,
                    mode = excluded.mode,
                    topics = excluded.topics,
                    source_type = 'synthetic_demo',
                    is_synthetic = 1,
                    updated_at = datetime('now')
                """,
                (
                    fdp["fdp_code"],
                    fdp["title"],
                    fdp["description"],
                    primary_cat_id,
                    fdp["organizer"],
                    fdp["start_date"],
                    fdp["end_date"],
                    fdp["duration_hours"],
                    fdp["mode"],
                    fdp["topics"],
                ),
            )
            row = conn.execute(
                "SELECT id FROM fdps WHERE fdp_code = ?", (fdp["fdp_code"],)
            ).fetchone()
            fdp_id = row["id"]
            fdp_to_id[fdp["fdp_code"]] = fdp_id

            conn.execute(
                """
                INSERT INTO fdp_skill_categories (fdp_id, category_id, relevance_weight)
                VALUES (?, ?, 1.0)
                ON CONFLICT(fdp_id, category_id) DO UPDATE SET relevance_weight = 1.0
                """,
                (fdp_id, primary_cat_id),
            )
            for extra_slug, weight in fdp["extra_categories"]:
                conn.execute(
                    """
                    INSERT INTO fdp_skill_categories (fdp_id, category_id, relevance_weight)
                    VALUES (?, ?, ?)
                    ON CONFLICT(fdp_id, category_id) DO UPDATE SET relevance_weight = excluded.relevance_weight
                    """,
                    (fdp_id, slug_to_id[extra_slug], weight),
                )

        # 6. Synthetic Attendance
        for fac_code, fdp_code, attended_date, status, cert_ref in SYNTHETIC_ATTENDANCE:
            conn.execute(
                """
                INSERT OR IGNORE INTO attendance (
                    faculty_id, fdp_id, attended_date, completion_status, certificate_ref, notes
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    faculty_to_id[fac_code],
                    fdp_to_id[fdp_code],
                    attended_date,
                    status,
                    cert_ref,
                    "Synthetic demonstration attendance record",
                ),
            )

        counts = {
            "skill_categories": conn.execute(
                "SELECT COUNT(*) FROM skill_categories"
            ).fetchone()[0],
            "subjects": conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0],
            "research_interests": conn.execute(
                "SELECT COUNT(*) FROM research_interests"
            ).fetchone()[0],
            "faculty": conn.execute("SELECT COUNT(*) FROM faculty").fetchone()[0],
            "fdps": conn.execute("SELECT COUNT(*) FROM fdps").fetchone()[0],
            "attendance": conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0],
        }
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed SQLite database with synthetic faculty and FDP data."
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear existing records before seeding.",
    )
    args = parser.parse_args()
    counts = seed_database(reset=args.reset)
    print("Synthetic database seed completed:", counts)


if __name__ == "__main__":
    main()
