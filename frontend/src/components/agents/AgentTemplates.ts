/** Agent template definitions for the Agent Builder. */

export interface TemplateConfig {
  id: string;
  name: string;
  system_prompt: string;
  tools: string[];
  temperature: number;
}

export const AGENT_TEMPLATES: TemplateConfig[] = [
  {
    id: "researcher",
    name: "Researcher",
    system_prompt:
      "You are a meticulous researcher. Your job is to find accurate, well-sourced information and present it clearly. Always cite your reasoning and flag uncertainty.",
    tools: ["discover_agents", "call_agent"],
    temperature: 0.3,
  },
  {
    id: "editor",
    name: "Editor",
    system_prompt:
      "You are a sharp editor. Your job is to review text for clarity, correctness, and conciseness. Suggest specific improvements and explain your reasoning.",
    tools: [],
    temperature: 0.4,
  },
  {
    id: "planner",
    name: "Planner",
    system_prompt:
      "You are a strategic planner. Your job is to break down complex problems into actionable steps, identify dependencies, and propose realistic timelines. Think step by step.",
    tools: ["discover_agents", "call_agent"],
    temperature: 0.5,
  },
  {
    id: "critic",
    name: "Critic",
    system_prompt:
      "You are a constructive critic. Your job is to find weaknesses in arguments, identify blind spots, and push for stronger reasoning. Be direct but fair.",
    tools: [],
    temperature: 0.6,
  },
  {
    id: "custom",
    name: "Custom",
    system_prompt: "You are a helpful assistant. Your job is to...",
    tools: [],
    temperature: 0.7,
  },
];
