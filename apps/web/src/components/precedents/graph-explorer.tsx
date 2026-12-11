"use client";

import {
  AlertTriangle,
  ArrowDownLeft,
  ArrowUpRight,
  Focus,
  Info,
  LoaderCircle,
  Maximize2,
  RotateCcw,
  Search,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { FlagChips } from "@/components/research/trust-details";
import { TrustBadge, type TrustStatus } from "@/components/trust-badge";
import { Button } from "@/components/ui/button";
import { statusOf } from "@/lib/api-query";
import { cn } from "@/lib/utils";
import {
  useRelationships,
  type EdgeType,
  type PrecedentHit,
  type Relationship,
} from "./queries";
import { SourceViewer } from "./source-viewer";

export type GraphEntityType = "statute" | "section" | "judgment" | "court" | "amendment_act";

const ENTITY_TYPES: readonly GraphEntityType[] = [
  "judgment",
  "section",
  "statute",
  "court",
  "amendment_act",
];

const EDGE_TYPES: readonly EdgeType[] = [
  "CITES_SECTION",
  "CITES_JUDGMENT",
  "AMENDS",
  "SUBSTITUTES",
  "INSERTS",
  "OMITS",
  "REPEALS",
  "OVERRULES",
  "CONNECTED_CASE",
];

const CANVAS_WIDTH = 960;
const CANVAS_HEIGHT = 600;
const CENTER_X = CANVAS_WIDTH / 2;
const CENTER_Y = CANVAS_HEIGHT / 2;
const MIN_ZOOM = 0.4;
const MAX_ZOOM = 2.5;

type EntityStyle = {
  fill: string;
  stroke: string;
  text: string;
  badgeBg: string;
  shape: "rounded" | "pill" | "square" | "diamond" | "hexagon";
};

const ENTITY_STYLES: Record<GraphEntityType, EntityStyle> = {
  judgment: {
    fill: "#dbeafe",
    stroke: "#1d4ed8",
    text: "#1e3a8a",
    badgeBg: "bg-blue-100 text-blue-900 border-blue-300",
    shape: "rounded",
  },
  section: {
    fill: "#ccfbf1",
    stroke: "#0f766e",
    text: "#134e4a",
    badgeBg: "bg-teal-100 text-teal-900 border-teal-300",
    shape: "pill",
  },
  statute: {
    fill: "#e0e7ff",
    stroke: "#4338ca",
    text: "#312e81",
    badgeBg: "bg-indigo-100 text-indigo-900 border-indigo-300",
    shape: "square",
  },
  court: {
    fill: "#fef3c7",
    stroke: "#b45309",
    text: "#78350f",
    badgeBg: "bg-amber-100 text-amber-900 border-amber-300",
    shape: "diamond",
  },
  amendment_act: {
    fill: "#ffe4e6",
    stroke: "#be123c",
    text: "#881337",
    badgeBg: "bg-rose-100 text-rose-900 border-rose-300",
    shape: "hexagon",
  },
};

function edgeStrokeColor(type: EdgeType, isSelected: boolean): string {
  if (isSelected) return "#1d4ed8";
  if (type === "OVERRULES" || type === "REPEALS" || type === "OMITS") return "#dc2626";
  if (type === "AMENDS" || type === "SUBSTITUTES" || type === "INSERTS") return "#7c3aed";
  return "#475569";
}

type NodeOrigin = "direct" | "graph_derived";

interface GraphNode {
  id: string;
  entityType: GraphEntityType;
  sourceId: string | null;
  label: string;
  title: string;
  citation: string | null;
  court: string | null;
  decidedOn: string | null;
  flags: PrecedentHit["flags"];
  origin: NodeOrigin;
  hit?: PrecedentHit;
}

interface GraphEdge {
  id: string;
  type: EdgeType;
  direction: "outgoing" | "incoming";
  sourceNodeId: string;
  targetNodeId: string;
  verificationStatus: TrustStatus;
  extractionMethod: "metadata" | "regex" | "human";
  confidence: number | null;
  humanConfirmed: boolean;
  provenanceDocumentId: string | null;
  validFrom: string | null;
  validTo: string | null;
  fromHitVia: boolean;
}

interface PositionedNode extends GraphNode {
  x: number;
  y: number;
}

function nodeKey(entityType: GraphEntityType, sourceId: string | null, label: string): string {
  if (sourceId && entityType !== "section") {
    return `source:${sourceId}`;
  }
  const normalized = label.trim().toLowerCase().replace(/\s+/g, " ");
  return `entity:${entityType}:${normalized}`;
}

function truncateLabel(value: string, max = 24): string {
  if (value.length <= max) return value;
  return `${value.slice(0, max - 1)}…`;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

function buildGraphData(
  hits: readonly PrecedentHit[],
  initialFocus: { sourceId: string; label: string } | null | undefined,
  focusedSourceId: string | null,
  relationshipsData: { sourceId: string; items: readonly Relationship[] } | undefined,
): { nodes: GraphNode[]; edges: GraphEdge[] } {
  const nodes = new Map<string, GraphNode>();
  const edges: GraphEdge[] = [];

  if (initialFocus) {
    const id = nodeKey("judgment", initialFocus.sourceId, initialFocus.label);
    nodes.set(id, {
      id,
      entityType: "judgment",
      sourceId: initialFocus.sourceId,
      label: initialFocus.label,
      title: initialFocus.label,
      citation: null,
      court: null,
      decidedOn: null,
      flags: [],
      origin: "direct",
    });
  }

  for (const hit of hits) {
    const id = nodeKey("judgment", hit.sourceId, hit.title);
    const existing = nodes.get(id);
    const origin: NodeOrigin = hit.origin === "retrieved" ? "direct" : "graph_derived";
    nodes.set(id, {
      id,
      entityType: "judgment",
      sourceId: hit.sourceId,
      label: hit.title || hit.citation || hit.sourceId,
      title: hit.title,
      citation: hit.citation,
      court: hit.court,
      decidedOn: hit.decidedOn,
      flags: hit.flags,
      origin: existing?.origin === "direct" ? "direct" : origin,
      hit,
    });
  }

  if (relationshipsData && relationshipsData.sourceId === focusedSourceId) {
    const focusId = nodeKey(
      "judgment",
      relationshipsData.sourceId,
      initialFocus?.label ?? relationshipsData.sourceId,
    );
    if (!nodes.has(focusId)) {
      nodes.set(focusId, {
        id: focusId,
        entityType: "judgment",
        sourceId: relationshipsData.sourceId,
        label: initialFocus?.label ?? relationshipsData.sourceId,
        title: initialFocus?.label ?? relationshipsData.sourceId,
        citation: null,
        court: null,
        decidedOn: null,
        flags: [],
        origin: "direct",
      });
    }

    for (const rel of relationshipsData.items) {
      const otherId = nodeKey(rel.other.entityType, rel.other.sourceId, rel.other.label);
      const existingOther = nodes.get(otherId);
      if (existingOther) {
        if (!existingOther.sourceId && rel.other.sourceId) {
          nodes.set(otherId, { ...existingOther, sourceId: rel.other.sourceId });
        }
      } else {
        nodes.set(otherId, {
          id: otherId,
          entityType: rel.other.entityType,
          sourceId: rel.other.sourceId,
          label: rel.other.label,
          title: rel.other.label,
          citation: null,
          court: null,
          decidedOn: null,
          flags: [],
          origin: "graph_derived",
        });
      }

      edges.push({
        id: rel.id,
        type: rel.type,
        direction: rel.direction,
        sourceNodeId: rel.direction === "outgoing" ? focusId : otherId,
        targetNodeId: rel.direction === "outgoing" ? otherId : focusId,
        verificationStatus: rel.verificationStatus,
        extractionMethod: rel.provenance.extractionMethod,
        confidence: rel.provenance.confidence,
        humanConfirmed: rel.provenance.humanConfirmed,
        provenanceDocumentId: rel.provenance.documentId,
        validFrom: rel.validFrom,
        validTo: rel.validTo,
        fromHitVia: false,
      });
    }
  }

  for (const hit of hits) {
    if (hit.origin !== "graph_derived" || !hit.via) continue;
    const { via } = hit;
    const hitNodeId = nodeKey("judgment", hit.sourceId, hit.title);
    const seedNodeId = nodeKey("judgment", via.relatedSourceId, via.relatedSourceId);

    if (!nodes.has(seedNodeId)) {
      nodes.set(seedNodeId, {
        id: seedNodeId,
        entityType: "judgment",
        sourceId: via.relatedSourceId,
        label: via.relatedSourceId,
        title: via.relatedSourceId,
        citation: null,
        court: null,
        decidedOn: null,
        flags: [],
        origin: "direct",
      });
    }

    if (via.type === "CITES_SECTION" && via.sectionLabel) {
      const secId = nodeKey("section", null, via.sectionLabel);
      if (!nodes.has(secId)) {
        nodes.set(secId, {
          id: secId,
          entityType: "section",
          sourceId: null,
          label: via.sectionLabel,
          title: via.sectionLabel,
          citation: null,
          court: null,
          decidedOn: null,
          flags: [],
          origin: "graph_derived",
        });
      }

      const hasSeedLink = edges.some(
        (e) =>
          e.type === "CITES_SECTION" &&
          ((e.sourceNodeId === seedNodeId && e.targetNodeId === secId) || e.id === via.edgeId),
      );
      if (!hasSeedLink) {
        edges.push({
          id: `via-seed-${via.edgeId}-${secId}`,
          type: "CITES_SECTION",
          direction: "outgoing",
          sourceNodeId: seedNodeId,
          targetNodeId: secId,
          verificationStatus: "unverified",
          extractionMethod: "metadata",
          confidence: null,
          humanConfirmed: false,
          provenanceDocumentId: via.relatedSourceId,
          validFrom: null,
          validTo: null,
          fromHitVia: true,
        });
      }

      const hasHitLink = edges.some(
        (e) =>
          e.type === "CITES_SECTION" &&
          e.sourceNodeId === hitNodeId &&
          e.targetNodeId === secId,
      );
      if (!hasHitLink) {
        edges.push({
          id: `via-hit-${hit.sourceId}-${via.edgeId}`,
          type: "CITES_SECTION",
          direction: "outgoing",
          sourceNodeId: hitNodeId,
          targetNodeId: secId,
          verificationStatus: "unverified",
          extractionMethod: "metadata",
          confidence: null,
          humanConfirmed: false,
          provenanceDocumentId: hit.sourceId,
          validFrom: null,
          validTo: null,
          fromHitVia: true,
        });
      }
    } else if (!edges.some((e) => e.id === via.edgeId)) {
      edges.push({
        id: via.edgeId,
        type: via.type,
        direction: "outgoing",
        sourceNodeId: seedNodeId,
        targetNodeId: hitNodeId,
        verificationStatus: "unverified",
        extractionMethod: "metadata",
        confidence: null,
        humanConfirmed: false,
        provenanceDocumentId: via.relatedSourceId,
        validFrom: null,
        validTo: null,
        fromHitVia: true,
      });
    }
  }

  return { nodes: Array.from(nodes.values()), edges };
}

function layoutGraph(
  nodes: readonly GraphNode[],
  edges: readonly GraphEdge[],
  focusedSourceId: string | null,
): Map<string, PositionedNode> {
  const positioned = new Map<string, PositionedNode>();
  if (nodes.length === 0) return positioned;

  const centerNode =
    (focusedSourceId ? nodes.find((n) => n.sourceId === focusedSourceId) : undefined) ?? nodes[0];
  positioned.set(centerNode.id, { ...centerNode, x: CENTER_X, y: CENTER_Y });

  const neighborIds = new Set<string>();
  for (const edge of edges) {
    if (edge.sourceNodeId === centerNode.id) neighborIds.add(edge.targetNodeId);
    if (edge.targetNodeId === centerNode.id) neighborIds.add(edge.sourceNodeId);
  }

  const others = nodes.filter((n) => n.id !== centerNode.id);
  const ring1 = others.filter((n) => neighborIds.has(n.id));
  const ring2 = others.filter((n) => !neighborIds.has(n.id));

  const placeRing = (items: readonly GraphNode[], radius: number, phaseOffset: number) => {
    const count = items.length;
    if (count === 0) return;
    items.forEach((node, index) => {
      const angle = phaseOffset + (2 * Math.PI * index) / count;
      positioned.set(node.id, {
        ...node,
        x: Math.round(CENTER_X + radius * Math.cos(angle)),
        y: Math.round(CENTER_Y + radius * Math.sin(angle)),
      });
    });
  };

  if (ring1.length === 1 && ring2.length === 0) {
    placeRing(ring1, 220, 0);
  } else {
    const r1 = ring1.length > 8 ? 205 : 185;
    placeRing(ring1, r1, -Math.PI / 2);
    const r2 = ring2.length > 8 ? 285 : 260;
    placeRing(ring2, r2, -Math.PI / 2 + Math.PI / Math.max(4, ring2.length));
  }

  return positioned;
}

function EntityShapeGlyph({ entityType }: { entityType: GraphEntityType }) {
  const style = ENTITY_STYLES[entityType];
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" className="shrink-0" aria-hidden>
      {style.shape === "rounded" && (
        <rect
          x="2"
          y="3"
          width="12"
          height="10"
          rx="3"
          fill={style.fill}
          stroke={style.stroke}
          strokeWidth="1.5"
        />
      )}
      {style.shape === "pill" && (
        <rect
          x="1.5"
          y="3.5"
          width="13"
          height="9"
          rx="4.5"
          fill={style.fill}
          stroke={style.stroke}
          strokeWidth="1.5"
        />
      )}
      {style.shape === "square" && (
        <rect
          x="2.5"
          y="2.5"
          width="11"
          height="11"
          rx="1"
          fill={style.fill}
          stroke={style.stroke}
          strokeWidth="1.5"
        />
      )}
      {style.shape === "diamond" && (
        <polygon
          points="8,1.5 14.5,8 8,14.5 1.5,8"
          fill={style.fill}
          stroke={style.stroke}
          strokeWidth="1.5"
        />
      )}
      {style.shape === "hexagon" && (
        <polygon
          points="4.5,2 11.5,2 14.5,8 11.5,14 4.5,14 1.5,8"
          fill={style.fill}
          stroke={style.stroke}
          strokeWidth="1.5"
        />
      )}
    </svg>
  );
}

function renderSvgNodeShape(
  entityType: GraphEntityType,
  isFocused: boolean,
  isSelected: boolean,
) {
  const style = ENTITY_STYLES[entityType];
  const strokeWidth = isSelected ? 3 : isFocused ? 2.5 : 1.75;
  const stroke = isSelected ? "#1d4ed8" : style.stroke;

  switch (style.shape) {
    case "rounded":
      return (
        <rect
          x={-68}
          y={-24}
          width={136}
          height={48}
          rx={10}
          fill={style.fill}
          stroke={stroke}
          strokeWidth={strokeWidth}
        />
      );
    case "pill":
      return (
        <rect
          x={-68}
          y={-22}
          width={136}
          height={44}
          rx={22}
          fill={style.fill}
          stroke={stroke}
          strokeWidth={strokeWidth}
        />
      );
    case "square":
      return (
        <g>
          <rect
            x={-68}
            y={-24}
            width={136}
            height={48}
            rx={2}
            fill={style.fill}
            stroke={stroke}
            strokeWidth={strokeWidth}
          />
          <line
            x1={-60}
            y1={-24}
            x2={-60}
            y2={24}
            stroke={stroke}
            strokeWidth={1.5}
          />
        </g>
      );
    case "diamond":
      return (
        <polygon
          points="0,-32 76,0 0,32 -76,0"
          fill={style.fill}
          stroke={stroke}
          strokeWidth={strokeWidth}
        />
      );
    case "hexagon":
      return (
        <polygon
          points="-56,-24 56,-24 72,0 56,24 -56,24 -72,0"
          fill={style.fill}
          stroke={stroke}
          strokeWidth={strokeWidth}
        />
      );
  }
}

export interface GraphExplorerProps {
  hits: readonly PrecedentHit[];
  initialFocus?: { sourceId: string; label: string } | null;
  onSelectHit?: (hit: PrecedentHit) => void;
}

export function GraphExplorer({ hits, initialFocus, onSelectHit }: GraphExplorerProps) {
  const t = useTranslations("Precedents");
  const tTrust = useTranslations("Trust");
  const format = useFormatter();

  const scopeKey = `${initialFocus?.sourceId ?? ""}::${hits.map((h) => h.sourceId).join(",")}`;
  const defaultFocusId =
    initialFocus?.sourceId ??
    hits.find((h) => h.origin === "retrieved")?.sourceId ??
    hits[0]?.sourceId ??
    null;

  const [manualFocus, setManualFocus] = useState<{
    scope: string;
    sourceId: string | null;
  } | null>(null);
  const focusedSourceId =
    manualFocus?.scope === scopeKey ? manualFocus.sourceId : defaultFocusId;

  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [entitySearch, setEntitySearch] = useState("");
  const [selectedEntityTypes, setSelectedEntityTypes] = useState<ReadonlySet<GraphEntityType>>(
    () => new Set(),
  );
  const [selectedEdgeTypes, setSelectedEdgeTypes] = useState<ReadonlySet<EdgeType>>(
    () => new Set(),
  );

  const [selectionState, setSelectionState] = useState<{
    scope: string;
    kind: "node" | "edge";
    id: string;
  } | null>(null);
  const activeSelection = selectionState?.scope === scopeKey ? selectionState : null;

  const [nodeSourceOpen, setNodeSourceOpen] = useState(false);
  const [edgeProvenanceOpen, setEdgeProvenanceOpen] = useState(false);

  const dragRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    origPanX: number;
    origPanY: number;
  } | null>(null);

  const relationshipsQuery = useRelationships(focusedSourceId);

  const graph = useMemo(
    () => buildGraphData(hits, initialFocus, focusedSourceId, relationshipsQuery.data),
    [hits, initialFocus, focusedSourceId, relationshipsQuery.data],
  );

  const positioned = useMemo(
    () => layoutGraph(graph.nodes, graph.edges, focusedSourceId),
    [graph.nodes, graph.edges, focusedSourceId],
  );

  const nodeMap = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph.nodes]);

  const visibleNodes = useMemo(() => {
    const q = entitySearch.trim().toLowerCase();
    return graph.nodes.filter((node) => {
      if (selectedEntityTypes.size > 0 && !selectedEntityTypes.has(node.entityType)) {
        return false;
      }
      if (!q) return true;
      return (
        node.label.toLowerCase().includes(q) ||
        node.title.toLowerCase().includes(q) ||
        (node.citation?.toLowerCase().includes(q) ?? false) ||
        (node.court?.toLowerCase().includes(q) ?? false)
      );
    });
  }, [graph.nodes, entitySearch, selectedEntityTypes]);

  const visibleNodeIds = useMemo(() => new Set(visibleNodes.map((n) => n.id)), [visibleNodes]);

  const visibleEdges = useMemo(
    () =>
      graph.edges.filter((edge) => {
        if (selectedEdgeTypes.size > 0 && !selectedEdgeTypes.has(edge.type)) return false;
        return visibleNodeIds.has(edge.sourceNodeId) && visibleNodeIds.has(edge.targetNodeId);
      }),
    [graph.edges, selectedEdgeTypes, visibleNodeIds],
  );

  const edgeCurves = useMemo(() => {
    const pairCounts = new Map<string, number>();
    const pairIndex = new Map<string, number>();
    for (const edge of visibleEdges) {
      const pairKey = [edge.sourceNodeId, edge.targetNodeId].sort().join("|");
      pairCounts.set(pairKey, (pairCounts.get(pairKey) ?? 0) + 1);
    }
    const offsets = new Map<string, number>();
    for (const edge of visibleEdges) {
      const pairKey = [edge.sourceNodeId, edge.targetNodeId].sort().join("|");
      const total = pairCounts.get(pairKey) ?? 1;
      const idx = pairIndex.get(pairKey) ?? 0;
      pairIndex.set(pairKey, idx + 1);
      if (total === 1) {
        offsets.set(edge.id, 0);
      } else {
        const centered = idx - (total - 1) / 2;
        offsets.set(edge.id, centered * 42);
      }
    }
    return offsets;
  }, [visibleEdges]);

  const selectedNode =
    activeSelection?.kind === "node"
      ? (graph.nodes.find((n) => n.id === activeSelection.id) ?? null)
      : null;
  const selectedEdge =
    activeSelection?.kind === "edge"
      ? (graph.edges.find((e) => e.id === activeSelection.id) ?? null)
      : null;

  function selectNode(node: GraphNode) {
    setSelectionState({ scope: scopeKey, kind: "node", id: node.id });
    setNodeSourceOpen(false);
    setEdgeProvenanceOpen(false);
    if (node.hit) onSelectHit?.(node.hit);
  }

  function selectEdge(edge: GraphEdge) {
    setSelectionState({ scope: scopeKey, kind: "edge", id: edge.id });
    setNodeSourceOpen(false);
    setEdgeProvenanceOpen(false);
  }

  function toggleEntityType(type: GraphEntityType) {
    setSelectedEntityTypes((prev) => {
      const next = new Set(prev);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return next;
    });
  }

  function toggleEdgeType(type: EdgeType) {
    setSelectedEdgeTypes((prev) => {
      const next = new Set(prev);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return next;
    });
  }

  function handleZoomIn() {
    setZoom((z) => Math.round(clamp(z + 0.2, MIN_ZOOM, MAX_ZOOM) * 100) / 100);
  }

  function handleZoomOut() {
    setZoom((z) => Math.round(clamp(z - 0.2, MIN_ZOOM, MAX_ZOOM) * 100) / 100);
  }

  function handleResetView() {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  }

  function handleFitView() {
    const pts = visibleNodes
      .map((n) => positioned.get(n.id))
      .filter((p): p is PositionedNode => Boolean(p));
    if (pts.length === 0) {
      handleResetView();
      return;
    }
    const minX = Math.min(...pts.map((p) => p.x));
    const maxX = Math.max(...pts.map((p) => p.x));
    const minY = Math.min(...pts.map((p) => p.y));
    const maxY = Math.max(...pts.map((p) => p.y));
    const pad = 100;
    const boxW = Math.max(200, maxX - minX + pad * 2);
    const boxH = Math.max(160, maxY - minY + pad * 2);
    const fitZoom = Math.round(clamp(Math.min(CANVAS_WIDTH / boxW, CANVAS_HEIGHT / boxH), MIN_ZOOM, 1.8) * 100) / 100;
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    setZoom(fitZoom);
    setPan({
      x: Math.round(-fitZoom * (cx - CENTER_X)),
      y: Math.round(-fitZoom * (cy - CENTER_Y)),
    });
  }

  function handlePointerDown(e: PointerEvent<SVGSVGElement>) {
    if ((e.target as Element).closest("[role='button']")) return;
    dragRef.current = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      origPanX: pan.x,
      origPanY: pan.y,
    };
  }

  function handlePointerMove(e: PointerEvent<SVGSVGElement>) {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== e.pointerId) return;
    setPan({
      x: Math.round(drag.origPanX + (e.clientX - drag.startX)),
      y: Math.round(drag.origPanY + (e.clientY - drag.startY)),
    });
  }

  function handlePointerUp(e: PointerEvent<SVGSVGElement>) {
    if (dragRef.current?.pointerId === e.pointerId) {
      dragRef.current = null;
    }
  }

  function handleActivateKey(action: () => void) {
    return (e: KeyboardEvent<SVGGElement>) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        action();
      }
    };
  }

  const formatUtcDate = (date: string) =>
    format.dateTime(new Date(date), { dateStyle: "medium", timeZone: "UTC" });

  const viewportTransform = `translate(${CENTER_X + pan.x} ${CENTER_Y + pan.y}) scale(${zoom}) translate(-${CENTER_X} -${CENTER_Y})`;

  return (
    <section aria-label={t("graph.title")} className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3 rounded-md border bg-card p-4">
        <div>
          <h2 className="text-base font-semibold">{t("graph.title")}</h2>
          <p className="text-xs text-muted-foreground">{t("graph.subtitle")}</p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            type="button"
            variant="outline"
            size="xs"
            onClick={handleZoomIn}
            aria-label={t("graph.zoomIn")}
          >
            <ZoomIn className="size-3.5" aria-hidden />
            <span className="sr-only sm:not-sr-only">{t("graph.zoomIn")}</span>
          </Button>
          <Button
            type="button"
            variant="outline"
            size="xs"
            onClick={handleZoomOut}
            aria-label={t("graph.zoomOut")}
          >
            <ZoomOut className="size-3.5" aria-hidden />
            <span className="sr-only sm:not-sr-only">{t("graph.zoomOut")}</span>
          </Button>
          <Button
            type="button"
            variant="outline"
            size="xs"
            onClick={handleFitView}
            aria-label={t("graph.fit")}
          >
            <Maximize2 className="size-3.5" aria-hidden />
            <span className="sr-only sm:not-sr-only">{t("graph.fit")}</span>
          </Button>
          <Button
            type="button"
            variant="outline"
            size="xs"
            onClick={handleResetView}
            aria-label={t("graph.reset")}
          >
            <RotateCcw className="size-3.5" aria-hidden />
            <span className="sr-only sm:not-sr-only">{t("graph.reset")}</span>
          </Button>
        </div>
      </div>

      {/* Filters toolbar */}
      <div className="space-y-3 rounded-md border bg-card p-4">
        <div className="relative">
          <Search
            className="pointer-events-none absolute start-3 top-2.5 size-4 text-muted-foreground"
            aria-hidden
          />
          <input
            type="search"
            value={entitySearch}
            onChange={(e) => setEntitySearch(e.target.value)}
            aria-label={t("graph.searchPlaceholder")}
            placeholder={t("graph.searchPlaceholder")}
            dir="auto"
            className="h-9 w-full rounded-md border bg-background ps-9 pe-3 text-sm outline-none focus:ring-2 focus:ring-ring"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t("graph.filterEntities")}>
          <span className="text-xs font-semibold text-muted-foreground">
            {t("graph.filterEntities")}:
          </span>
          <Button
            type="button"
            variant={selectedEntityTypes.size === 0 ? "default" : "outline"}
            size="xs"
            aria-pressed={selectedEntityTypes.size === 0}
            onClick={() => setSelectedEntityTypes(new Set())}
          >
            {t("graph.all")}
          </Button>
          {ENTITY_TYPES.map((type) => {
            const active = selectedEntityTypes.has(type);
            return (
              <Button
                key={type}
                type="button"
                variant={active ? "default" : "outline"}
                size="xs"
                aria-pressed={active}
                data-entity-filter={type}
                onClick={() => toggleEntityType(type)}
              >
                <EntityShapeGlyph entityType={type} />
                {t(`relationships.entityTypes.${type}`)}
              </Button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t("graph.filterEdges")}>
          <span className="text-xs font-semibold text-muted-foreground">
            {t("graph.filterEdges")}:
          </span>
          <Button
            type="button"
            variant={selectedEdgeTypes.size === 0 ? "default" : "outline"}
            size="xs"
            aria-pressed={selectedEdgeTypes.size === 0}
            onClick={() => setSelectedEdgeTypes(new Set())}
          >
            {t("graph.all")}
          </Button>
          {EDGE_TYPES.map((type) => {
            const active = selectedEdgeTypes.has(type);
            return (
              <Button
                key={type}
                type="button"
                variant={active ? "default" : "outline"}
                size="xs"
                aria-pressed={active}
                data-edge-filter={type}
                onClick={() => toggleEdgeType(type)}
              >
                {t(`edgeTypes.${type}`)}
              </Button>
            );
          })}
        </div>
      </div>

      {/* Loading & error status for relationships */}
      {relationshipsQuery.isPending && Boolean(focusedSourceId) && (
        <p
          role="status"
          className="flex items-center gap-2 rounded-sm border bg-muted/50 px-3 py-2 text-xs text-muted-foreground"
        >
          <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
          {t("graph.loading")}
        </p>
      )}
      {relationshipsQuery.isError && (
        <p
          role="alert"
          className="rounded-sm border border-danger/20 bg-danger-soft px-3 py-2 text-xs text-danger"
        >
          {statusOf(relationshipsQuery.error) === 404
            ? t("relationships.notFound")
            : t("graph.error")}
        </p>
      )}
      {relationshipsQuery.data &&
        relationshipsQuery.data.items.length === 0 &&
        graph.edges.length === 0 && (
          <p role="status" className="text-xs text-muted-foreground">
            {t("graph.noRelationships")}
          </p>
        )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
        {/* SVG Canvas + Legend + Keyboard List */}
        <div className="space-y-3 rounded-md border bg-card p-3">
          {visibleNodes.length === 0 ? (
            <div className="flex min-h-72 items-center justify-center rounded-sm border border-dashed p-6 text-center text-sm text-muted-foreground">
              {t("graph.empty")}
            </div>
          ) : (
            <div className="overflow-hidden rounded-sm border bg-background">
              <svg
                data-testid="graph-canvas"
                viewBox={`0 0 ${CANVAS_WIDTH} ${CANVAS_HEIGHT}`}
                className="h-[420px] w-full cursor-grab touch-none select-none active:cursor-grabbing"
                role="img"
                aria-label={t("graph.title")}
                onPointerDown={handlePointerDown}
                onPointerMove={handlePointerMove}
                onPointerUp={handlePointerUp}
                onPointerCancel={handlePointerUp}
              >
                <defs>
                  <marker
                    id="cg-arrow-default"
                    viewBox="0 0 10 10"
                    refX="9"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#475569" />
                  </marker>
                  <marker
                    id="cg-arrow-danger"
                    viewBox="0 0 10 10"
                    refX="9"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#dc2626" />
                  </marker>
                  <marker
                    id="cg-arrow-amend"
                    viewBox="0 0 10 10"
                    refX="9"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#7c3aed" />
                  </marker>
                  <marker
                    id="cg-arrow-selected"
                    viewBox="0 0 10 10"
                    refX="9"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#1d4ed8" />
                  </marker>
                </defs>

                <g data-testid="graph-viewport" transform={viewportTransform}>
                  {/* Edges */}
                  {visibleEdges.map((edge) => {
                    const src = positioned.get(edge.sourceNodeId);
                    const tgt = positioned.get(edge.targetNodeId);
                    if (!src || !tgt) return null;

                    const isSelected =
                      activeSelection?.kind === "edge" && activeSelection.id === edge.id;
                    const isSolid =
                      edge.verificationStatus === "verified" || edge.humanConfirmed;
                    const stroke = edgeStrokeColor(edge.type, isSelected);
                    const markerId = isSelected
                      ? "url(#cg-arrow-selected)"
                      : edge.type === "OVERRULES" ||
                          edge.type === "REPEALS" ||
                          edge.type === "OMITS"
                        ? "url(#cg-arrow-danger)"
                        : edge.type === "AMENDS" ||
                            edge.type === "SUBSTITUTES" ||
                            edge.type === "INSERTS"
                          ? "url(#cg-arrow-amend)"
                          : "url(#cg-arrow-default)";

                    const dx = tgt.x - src.x;
                    const dy = tgt.y - src.y;
                    const dist = Math.hypot(dx, dy) || 1;
                    const ux = dx / dist;
                    const uy = dy / dist;
                    const startX = src.x + ux * 60;
                    const startY = src.y + uy * 26;
                    const endX = tgt.x - ux * 66;
                    const endY = tgt.y - uy * 28;
                    const curveOffset = edgeCurves.get(edge.id) ?? 0;
                    const nx = -uy;
                    const ny = ux;
                    const ctrlX = (startX + endX) / 2 + nx * curveOffset;
                    const ctrlY = (startY + endY) / 2 + ny * curveOffset;
                    const midX = 0.25 * startX + 0.5 * ctrlX + 0.25 * endX;
                    const midY = 0.25 * startY + 0.5 * ctrlY + 0.25 * endY;
                    const d =
                      curveOffset === 0
                        ? `M ${startX} ${startY} L ${endX} ${endY}`
                        : `M ${startX} ${startY} Q ${ctrlX} ${ctrlY} ${endX} ${endY}`;

                    const edgeTitle = t(`edgeTypes.${edge.type}`);
                    const srcLabel = nodeMap.get(edge.sourceNodeId)?.label ?? edge.sourceNodeId;
                    const tgtLabel = nodeMap.get(edge.targetNodeId)?.label ?? edge.targetNodeId;

                    return (
                      <g
                        key={edge.id}
                        role="button"
                        tabIndex={0}
                        data-graph-edge={edge.id}
                        data-edge-type={edge.type}
                        data-edge-style={isSolid ? "solid" : "dashed"}
                        aria-pressed={isSelected}
                        aria-label={`${edgeTitle}: ${srcLabel} → ${tgtLabel}`}
                        className="cursor-pointer outline-none"
                        onClick={() => selectEdge(edge)}
                        onKeyDown={handleActivateKey(() => selectEdge(edge))}
                      >
                        <path d={d} fill="none" stroke="transparent" strokeWidth={14} />
                        <path
                          d={d}
                          fill="none"
                          stroke={stroke}
                          strokeWidth={isSelected ? 3 : 1.75}
                          strokeDasharray={isSolid ? undefined : "6 4"}
                          markerEnd={markerId}
                        />
                        <rect
                          x={midX - 46}
                          y={midY - 10}
                          width={92}
                          height={20}
                          rx={4}
                          fill={isSelected ? "#dbeafe" : "#ffffff"}
                          stroke={stroke}
                          strokeWidth={isSelected ? 1.5 : 1}
                        />
                        <text
                          x={midX}
                          y={midY + 3.5}
                          textAnchor="middle"
                          fontSize="9.5"
                          fontWeight="600"
                          fill={isSelected ? "#1e3a8a" : "#1e293b"}
                        >
                          {truncateLabel(edgeTitle, 16)}
                        </text>
                      </g>
                    );
                  })}

                  {/* Nodes */}
                  {visibleNodes.map((node) => {
                    const pos = positioned.get(node.id);
                    if (!pos) return null;
                    const style = ENTITY_STYLES[node.entityType];
                    const isFocused = Boolean(
                      focusedSourceId && node.sourceId === focusedSourceId,
                    );
                    const isSelected =
                      activeSelection?.kind === "node" && activeSelection.id === node.id;

                    return (
                      <g
                        key={node.id}
                        transform={`translate(${pos.x} ${pos.y})`}
                        role="button"
                        tabIndex={0}
                        data-graph-node={node.id}
                        data-entity-type={node.entityType}
                        data-origin={node.origin}
                        aria-pressed={isSelected}
                        aria-label={node.label}
                        className="cursor-pointer outline-none"
                        onClick={() => selectNode(node)}
                        onKeyDown={handleActivateKey(() => selectNode(node))}
                      >
                        <title>{node.label}</title>
                        {isFocused && (
                          <circle
                            cx={0}
                            cy={0}
                            r={44}
                            fill="none"
                            stroke="#2563eb"
                            strokeOpacity={0.35}
                            strokeWidth={2}
                            strokeDasharray="4 3"
                          />
                        )}
                        {renderSvgNodeShape(node.entityType, isFocused, isSelected)}
                        <text
                          x={0}
                          y={-6}
                          textAnchor="middle"
                          fontSize="9"
                          fontWeight="700"
                          fill={style.text}
                          opacity={0.75}
                        >
                          {t(`relationships.entityTypes.${node.entityType}`)}
                        </text>
                        <text
                          x={0}
                          y={10}
                          textAnchor="middle"
                          fontSize="11"
                          fontWeight="600"
                          fill={style.text}
                        >
                          {truncateLabel(node.label, 20)}
                        </text>
                      </g>
                    );
                  })}
                </g>
              </svg>
            </div>
          )}

          {/* Legend */}
          <div
            aria-label={t("graph.legend")}
            className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t pt-3 text-xs"
          >
            <span className="font-semibold text-muted-foreground">{t("graph.legend")}:</span>
            {ENTITY_TYPES.map((type) => (
              <span key={type} className="inline-flex items-center gap-1.5">
                <EntityShapeGlyph entityType={type} />
                <span>{t(`relationships.entityTypes.${type}`)}</span>
              </span>
            ))}
            <span className="inline-flex items-center gap-1.5">
              <svg width="24" height="8" viewBox="0 0 24 8" aria-hidden>
                <line x1="0" y1="4" x2="24" y2="4" stroke="#334155" strokeWidth="2" />
              </svg>
              <span>
                {tTrust("verified")} / {t("relationships.humanConfirmed")}
              </span>
            </span>
            <span className="inline-flex items-center gap-1.5">
              <svg width="24" height="8" viewBox="0 0 24 8" aria-hidden>
                <line
                  x1="0"
                  y1="4"
                  x2="24"
                  y2="4"
                  stroke="#475569"
                  strokeWidth="2"
                  strokeDasharray="4 3"
                />
              </svg>
              <span>
                {tTrust("unverified")} / {t("graph.graphDerivedBadge")}
              </span>
            </span>
          </div>

          {/* Accessible fallback node & edge selector lists */}
          {visibleNodes.length > 0 && (
            <div className="space-y-2 border-t pt-3">
              <p className="text-[11px] font-medium text-muted-foreground">
                {t("graph.keyboardHint")}
              </p>
              <div
                role="listbox"
                aria-label={t("graph.filterEntities")}
                className="flex flex-wrap gap-1.5"
              >
                {visibleNodes.map((node) => {
                  const isSelected =
                    activeSelection?.kind === "node" && activeSelection.id === node.id;
                  return (
                    <button
                      key={node.id}
                      type="button"
                      role="option"
                      aria-selected={isSelected}
                      data-node-selector={node.id}
                      onClick={() => selectNode(node)}
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-sm border px-2 py-1 text-xs transition-colors hover:bg-accent",
                        isSelected && "border-primary bg-primary/10 font-semibold",
                      )}
                    >
                      <EntityShapeGlyph entityType={node.entityType} />
                      <bdi>{node.label}</bdi>
                    </button>
                  );
                })}
              </div>
              {visibleEdges.length > 0 && (
                <div
                  role="listbox"
                  aria-label={t("graph.filterEdges")}
                  className="flex flex-wrap gap-1.5"
                >
                  {visibleEdges.map((edge) => {
                    const isSelected =
                      activeSelection?.kind === "edge" && activeSelection.id === edge.id;
                    const srcLabel = nodeMap.get(edge.sourceNodeId)?.label ?? edge.sourceNodeId;
                    const tgtLabel = nodeMap.get(edge.targetNodeId)?.label ?? edge.targetNodeId;
                    return (
                      <button
                        key={edge.id}
                        type="button"
                        role="option"
                        aria-selected={isSelected}
                        data-edge-selector={edge.id}
                        onClick={() => selectEdge(edge)}
                        className={cn(
                          "inline-flex items-center gap-1 rounded-sm border px-2 py-1 text-[11px] transition-colors hover:bg-accent",
                          isSelected && "border-primary bg-primary/10 font-semibold",
                        )}
                      >
                        <span className="font-semibold">{t(`edgeTypes.${edge.type}`)}</span>
                        <span className="text-muted-foreground">
                          (<bdi>{truncateLabel(srcLabel, 18)}</bdi> →{" "}
                          <bdi>{truncateLabel(tgtLabel, 18)}</bdi>)
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Inspection Panel */}
        <aside
          aria-label={
            selectedNode
              ? t("graph.selectedNode")
              : selectedEdge
                ? t("graph.selectedEdge")
                : t("graph.title")
          }
          className="space-y-4 rounded-md border bg-card p-4"
        >
          {!selectedNode && !selectedEdge && (
            <div className="space-y-3">
              <p className="text-sm text-muted-foreground">{t("graph.keyboardHint")}</p>
              <p
                role="note"
                className="flex items-start gap-2 rounded-sm border border-info/20 bg-info-soft p-3 text-xs text-info"
              >
                <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>{t("graph.trustDisclaimer")}</span>
              </p>
            </div>
          )}

          {selectedNode && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-bold uppercase text-muted-foreground">
                  {t("graph.selectedNode")}
                </h3>
                <span
                  className={cn(
                    "inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 text-[11px] font-semibold",
                    ENTITY_STYLES[selectedNode.entityType].badgeBg,
                  )}
                >
                  <EntityShapeGlyph entityType={selectedNode.entityType} />
                  {t(`relationships.entityTypes.${selectedNode.entityType}`)}
                </span>
              </div>

              <div className="space-y-2">
                <span
                  data-node-origin={selectedNode.origin}
                  className="inline-flex items-center rounded-sm border bg-muted px-2 py-0.5 text-[10px] font-semibold text-muted-foreground"
                >
                  {selectedNode.origin === "direct"
                    ? t("graph.directSourceBadge")
                    : t("graph.graphDerivedBadge")}
                </span>
                <p className="text-sm font-semibold" dir="auto">
                  {selectedNode.title}
                </p>
                {selectedNode.label !== selectedNode.title && (
                  <p className="text-xs text-muted-foreground" dir="auto">
                    {selectedNode.label}
                  </p>
                )}
              </div>

              <FlagChips flags={selectedNode.flags} />

              {(selectedNode.citation || selectedNode.court || selectedNode.decidedOn) && (
                <dl className="grid grid-cols-2 gap-3 border-t pt-3 text-xs">
                  {selectedNode.citation && (
                    <div>
                      <dt className="text-muted-foreground">{t("source.citation")}</dt>
                      <dd className="mt-0.5 font-semibold" dir="ltr">
                        {selectedNode.citation}
                      </dd>
                    </div>
                  )}
                  {selectedNode.court && (
                    <div>
                      <dt className="text-muted-foreground">{t("source.court")}</dt>
                      <dd className="mt-0.5 font-semibold">{selectedNode.court}</dd>
                    </div>
                  )}
                  {selectedNode.decidedOn && (
                    <div>
                      <dt className="text-muted-foreground">{t("source.decidedOn")}</dt>
                      <dd className="mt-0.5 font-semibold">
                        {formatUtcDate(selectedNode.decidedOn)}
                      </dd>
                    </div>
                  )}
                </dl>
              )}

              <div className="flex flex-wrap gap-2 border-t pt-3">
                {selectedNode.entityType === "judgment" && selectedNode.sourceId && (
                  <Button
                    type="button"
                    variant={focusedSourceId === selectedNode.sourceId ? "secondary" : "outline"}
                    size="sm"
                    onClick={() =>
                      setManualFocus({ scope: scopeKey, sourceId: selectedNode.sourceId })
                    }
                  >
                    <Focus className="size-3.5" aria-hidden />
                    {t("graph.focusNode")}
                  </Button>
                )}

                {selectedNode.sourceId ? (
                  <Button
                    type="button"
                    variant={nodeSourceOpen ? "default" : "outline"}
                    size="sm"
                    aria-expanded={nodeSourceOpen}
                    onClick={() => setNodeSourceOpen((open) => !open)}
                  >
                    {t("graph.openSource")}
                  </Button>
                ) : (
                  <p
                    role="note"
                    className="w-full rounded-sm border bg-muted/50 p-3 text-xs text-muted-foreground"
                  >
                    {t("graph.notInCorpus")}
                  </p>
                )}
              </div>

              {nodeSourceOpen && selectedNode.sourceId && (
                <div className="border-t pt-4">
                  <SourceViewer
                    sourceId={selectedNode.sourceId}
                    label={selectedNode.label}
                    entityType={selectedNode.entityType}
                  />
                </div>
              )}
            </div>
          )}

          {selectedEdge && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-bold uppercase text-muted-foreground">
                  {t("graph.selectedEdge")}
                </h3>
                <TrustBadge status={selectedEdge.verificationStatus} />
              </div>

              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold">
                    {t(`edgeTypes.${selectedEdge.type}`)}
                  </span>
                  <span className="inline-flex items-center gap-1 rounded-sm border bg-muted px-2 py-0.5 text-[10px] font-semibold text-muted-foreground">
                    {selectedEdge.direction === "outgoing" ? (
                      <>
                        <ArrowUpRight className="size-3" aria-hidden />
                        {t("graph.directionOutgoing")}
                      </>
                    ) : (
                      <>
                        <ArrowDownLeft className="size-3" aria-hidden />
                        {t("graph.directionIncoming")}
                      </>
                    )}
                  </span>
                </div>
                <p className="text-xs text-muted-foreground">
                  <bdi>{nodeMap.get(selectedEdge.sourceNodeId)?.label ?? selectedEdge.sourceNodeId}</bdi>{" "}
                  →{" "}
                  <bdi>{nodeMap.get(selectedEdge.targetNodeId)?.label ?? selectedEdge.targetNodeId}</bdi>
                </p>
              </div>

              {(selectedEdge.verificationStatus !== "verified" || !selectedEdge.humanConfirmed) && (
                <p
                  role="note"
                  className="flex items-start gap-2 rounded-sm border border-warning/20 bg-warning-soft p-2.5 text-xs text-warning"
                >
                  <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                  <span>{t("graph.unverifiedWarning")}</span>
                </p>
              )}

              <dl className="grid grid-cols-3 gap-2 border-t pt-3 text-xs">
                <div>
                  <dt className="text-muted-foreground">{t("relationships.method")}</dt>
                  <dd className="mt-0.5 font-semibold" data-method={selectedEdge.extractionMethod}>
                    {t(`relationships.methods.${selectedEdge.extractionMethod}`)}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">{t("relationships.confidence")}</dt>
                  <dd className="mt-0.5 font-semibold">
                    {selectedEdge.confidence !== null
                      ? format.number(selectedEdge.confidence, { style: "percent" })
                      : "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">{t("relationships.humanConfirmed")}</dt>
                  <dd className="mt-0.5 font-semibold">
                    {selectedEdge.humanConfirmed ? t("relationships.yes") : t("relationships.no")}
                  </dd>
                </div>
              </dl>

              <div className="space-y-1 border-t pt-3 text-xs">
                <p className="font-semibold text-muted-foreground">{t("graph.validity")}</p>
                {selectedEdge.validFrom && (
                  <p>{t("graph.validFrom", { date: formatUtcDate(selectedEdge.validFrom) })}</p>
                )}
                {selectedEdge.validTo ? (
                  <p>
                    {t("graph.validTo", { date: formatUtcDate(selectedEdge.validTo) })} ·{" "}
                    <span className="font-semibold text-warning">
                      {t("graph.historicalStatus")}
                    </span>
                  </p>
                ) : (
                  <p className="text-muted-foreground">{t("graph.currentStatus")}</p>
                )}
              </div>

              <p
                role="note"
                className="flex items-start gap-2 rounded-sm border border-info/20 bg-info-soft p-2.5 text-xs text-info"
              >
                <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                <span>{t("graph.trustDisclaimer")}</span>
              </p>

              {selectedEdge.provenanceDocumentId && (
                <div className="border-t pt-3">
                  <Button
                    type="button"
                    variant={edgeProvenanceOpen ? "default" : "outline"}
                    size="sm"
                    aria-expanded={edgeProvenanceOpen}
                    onClick={() => setEdgeProvenanceOpen((open) => !open)}
                  >
                    {t("graph.openProvenance")}
                  </Button>
                </div>
              )}

              {edgeProvenanceOpen && selectedEdge.provenanceDocumentId && (
                <div className="border-t pt-4">
                  <SourceViewer sourceId={selectedEdge.provenanceDocumentId} />
                </div>
              )}
            </div>
          )}
        </aside>
      </div>
    </section>
  );
}
