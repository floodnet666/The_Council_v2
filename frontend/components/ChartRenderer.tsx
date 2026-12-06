"use client";

import dynamic from "next/dynamic";
import { useMemo } from "react";

const Plot = dynamic(() => import("react-plotly.js"), {
    ssr: false,
    loading: () => (
        <div className="h-64 animate-pulse bg-gray-800 rounded-lg flex items-center justify-center text-xs text-gray-500">
            Initializing Chart Engine...
        </div>
    ),
});

export type AxisScale = "linear" | "log" | "date" | "category";

export interface ChartConfig {
    chart_type: string;
    title?: string;
    x_axis: string;
    y_axis?: string | null;
    color_by?: string | null;
    z_axis?: string | null;
    orientation?: "v" | "h" | null;
    barmode?: "group" | "stack" | null;
    x_scale?: AxisScale | null;
    y_scale?: AxisScale | null;
}

export interface ChartRendererProps {
    config: ChartConfig | null | undefined;
    data: Record<string, unknown>[] | null | undefined;
}

export interface PlotlySpec {
    traces: Record<string, unknown>[];
    layoutOverrides: Record<string, unknown>;
}

const SERIES_PALETTE = [
    "#38bdf8",
    "#a1a1aa",
    "#34d399",
    "#f59e0b",
    "#f472b6",
    "#818cf8",
    "#e4e4e7",
];

function groupRowsBySeries(
    data: Record<string, unknown>[],
    seriesCol: string
): Array<[string, Record<string, unknown>[]]> {
    const groups = new Map<string, Record<string, unknown>[]>();
    for (const row of data) {
        const key = String(row[seriesCol] ?? "N/A");
        const bucket = groups.get(key);
        if (bucket) {
            bucket.push(row);
        } else {
            groups.set(key, [row]);
        }
    }
    return Array.from(groups.entries());
}

export function buildPlotlySpec(
    config: ChartConfig,
    data: Record<string, unknown>[]
): PlotlySpec {
    const ctype = config.chart_type;
    const xCol = config.x_axis;
    const yCol = config.y_axis ?? undefined;
    const colorCol = config.color_by ?? undefined;
    const zCol = config.z_axis ?? undefined;

    const layoutOverrides: Record<string, unknown> = {};
    const traces: Record<string, unknown>[] = [];

    if (ctype === "pie" || ctype === "donut") {
        traces.push({
            type: "pie",
            name: config.title || "Data",
            labels: data.map((row) => row[xCol]),
            values: yCol ? data.map((row) => row[yCol]) : [],
            hole: ctype === "donut" ? 0.45 : 0,
            marker: { colors: SERIES_PALETTE },
            textinfo: "percent",
            hoverinfo: "label+percent+value",
        });
        return { traces, layoutOverrides };
    }

    if (ctype === "horizontal_bar") {
        traces.push({
            type: "bar",
            orientation: "h",
            name: config.title || "Data",
            x: yCol ? data.map((row) => row[yCol]) : [],
            y: data.map((row) => row[xCol]),
            marker: { color: "#38bdf8", opacity: 0.85 },
        });
        layoutOverrides.xaxis = {
            title: { text: yCol || "", font: { size: 10 } },
            type: config.x_scale || "linear",
        };
        layoutOverrides.yaxis = {
            title: { text: xCol, font: { size: 10 } },
            type: config.y_scale || "category",
            automargin: true,
        };
        return { traces, layoutOverrides };
    }

    if (ctype === "grouped_bar" || ctype === "stacked_bar") {
        layoutOverrides.barmode =
            config.barmode || (ctype === "stacked_bar" ? "stack" : "group");
        if (colorCol) {
            const grouped = groupRowsBySeries(data, colorCol);
            grouped.forEach(([seriesName, rows], idx) => {
                traces.push({
                    type: "bar",
                    name: seriesName,
                    x: rows.map((r) => r[xCol]),
                    y: yCol ? rows.map((r) => r[yCol]) : [],
                    marker: {
                        color: SERIES_PALETTE[idx % SERIES_PALETTE.length],
                        opacity: 0.88,
                    },
                });
            });
        } else {
            traces.push({
                type: "bar",
                name: config.title || "Data",
                x: data.map((r) => r[xCol]),
                y: yCol ? data.map((r) => r[yCol]) : [],
                marker: { color: "#38bdf8", opacity: 0.85 },
            });
        }
        return { traces, layoutOverrides };
    }

    if (ctype === "line" || ctype === "area") {
        const isArea = ctype === "area";
        if (colorCol) {
            const grouped = groupRowsBySeries(data, colorCol);
            grouped.forEach(([seriesName, rows], idx) => {
                traces.push({
                    type: "scatter",
                    mode: isArea ? "lines" : "lines+markers",
                    fill: isArea ? (idx === 0 ? "tozeroy" : "tonexty") : undefined,
                    name: seriesName,
                    x: rows.map((r) => r[xCol]),
                    y: yCol ? rows.map((r) => r[yCol]) : [],
                    line: {
                        color: SERIES_PALETTE[idx % SERIES_PALETTE.length],
                        width: 2,
                    },
                });
            });
        } else {
            traces.push({
                type: "scatter",
                mode: isArea ? "lines" : "lines+markers",
                fill: isArea ? "tozeroy" : undefined,
                name: config.title || "Data",
                x: data.map((r) => r[xCol]),
                y: yCol ? data.map((r) => r[yCol]) : [],
                line: { color: "#38bdf8", width: 2 },
                marker: { size: 5, color: "#e4e4e7" },
            });
        }
        return { traces, layoutOverrides };
    }

    if (ctype === "scatter") {
        if (colorCol) {
            const grouped = groupRowsBySeries(data, colorCol);
            grouped.forEach(([seriesName, rows], idx) => {
                traces.push({
                    type: "scatter",
                    mode: "markers",
                    name: seriesName,
                    x: rows.map((r) => r[xCol]),
                    y: yCol ? rows.map((r) => r[yCol]) : [],
                    marker: {
                        size: 8,
                        color: SERIES_PALETTE[idx % SERIES_PALETTE.length],
                        opacity: 0.75,
                    },
                });
            });
        } else {
            traces.push({
                type: "scatter",
                mode: "markers",
                name: config.title || "Data",
                x: data.map((r) => r[xCol]),
                y: yCol ? data.map((r) => r[yCol]) : [],
                marker: { size: 8, color: "#38bdf8", opacity: 0.72 },
            });
        }
        return { traces, layoutOverrides };
    }

    if (ctype === "histogram") {
        traces.push({
            type: "histogram",
            name: config.title || xCol,
            x: data.map((r) => r[xCol]),
            marker: { color: "#38bdf8", opacity: 0.8 },
        });
        layoutOverrides.yaxis = {
            title: { text: "Frequência", font: { size: 10 } },
            type: config.y_scale || "linear",
        };
        return { traces, layoutOverrides };
    }

    if (ctype === "box") {
        traces.push({
            type: "box",
            name: config.title || yCol || xCol,
            x: xCol !== yCol ? data.map((r) => r[xCol]) : undefined,
            y: yCol ? data.map((r) => r[yCol]) : data.map((r) => r[xCol]),
            boxpoints: "outliers",
            marker: { color: "#38bdf8" },
            line: { color: "#e4e4e7" },
        });
        return { traces, layoutOverrides };
    }

    if (ctype === "heatmap") {
        traces.push({
            type: "heatmap",
            name: config.title || zCol || "Heatmap",
            x: data.map((r) => r[xCol]),
            y: yCol ? data.map((r) => r[yCol]) : [],
            z: zCol ? data.map((r) => r[zCol]) : [],
            colorscale: "Viridis",
        });
        return { traces, layoutOverrides };
    }

    // Default vertical bar
    traces.push({
        type: "bar",
        orientation: "v",
        name: config.title || "Data",
        x: data.map((row) => row[xCol]),
        y: yCol ? data.map((row) => row[yCol]) : [],
        marker: { color: "#38bdf8", opacity: 0.85 },
    });
    return { traces, layoutOverrides };
}

export default function ChartRenderer({ config, data }: ChartRendererProps) {
    const spec = useMemo(() => {
        if (!config || !data || data.length === 0) return null;
        return buildPlotlySpec(config, data);
    }, [config, data]);

    if (!config || !data || data.length === 0 || !spec) {
        return (
            <div className="text-red-500 text-xs p-2 border border-red-900/30 rounded">
                Invalid Chart Specification
            </div>
        );
    }

    const baseXAxis: Record<string, unknown> = {
        title: { text: config.x_axis, font: { size: 10 } },
        gridcolor: "rgba(255,255,255,0.04)",
        zerolinecolor: "rgba(255,255,255,0.08)",
        showline: false,
        ...(config.x_scale ? { type: config.x_scale } : {}),
        ...((spec.layoutOverrides.xaxis as Record<string, unknown>) || {}),
    };

    const baseYAxis: Record<string, unknown> = {
        title: { text: config.y_axis || "", font: { size: 10 } },
        gridcolor: "rgba(255,255,255,0.04)",
        zerolinecolor: "rgba(255,255,255,0.08)",
        showline: false,
        ...(config.y_scale ? { type: config.y_scale } : {}),
        ...((spec.layoutOverrides.yaxis as Record<string, unknown>) || {}),
    };

    const isRadial = config.chart_type === "pie" || config.chart_type === "donut";
    const layout: Record<string, unknown> = {
        title: {
            text: config.title || "Visualização",
            font: { size: 14, color: "#a1a1aa", family: "Inter, sans-serif" },
        },
        autosize: true,
        margin: { l: 50, r: 20, t: 40, b: 45 },
        paper_bgcolor: "rgba(0,0,0,0)",
        plot_bgcolor: "rgba(0,0,0,0)",
        font: { color: "#a1a1aa", family: "Inter, sans-serif", size: 11 },
        hoverlabel: {
            bgcolor: "#18181b",
            bordercolor: "#27272a",
            font: { color: "#e4e4e7", family: "Inter, sans-serif" },
        },
        ...(spec.layoutOverrides.barmode ? { barmode: spec.layoutOverrides.barmode } : {}),
        ...(isRadial ? {} : { xaxis: baseXAxis, yaxis: baseYAxis }),
    };

    return (
        <div className="w-full h-80 glass-panel rounded-xl overflow-hidden my-4">
            <Plot
                data={spec.traces}
                layout={layout}
                config={{
                    displayModeBar: false,
                    responsive: true,
                }}
                useResizeHandler={true}
                className="w-full h-full animate-in fade-in slide-in-from-bottom-2 duration-700"
            />
        </div>
    );
}
