import re
import os
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from plot_style import PALETTE, COLORS


def analyze_peak_matching_quality(df, units="nm"):
    """
    Analyze quality of peak matching across labs and optical paths.
    
    Args:
        df: DataFrame with columns:
            - spe: detected peak position (nm)
            - reference: matched NIST reference (nm)
            - distances: matching distance (nm)
            - inlier_mask: whether peak was kept as inlier
            - optical_path: instrument configuration
            - laser_wl: laser wavelength
            - key: lab identifier
            - match_mode: matching algorithm used
            - before_after: calibration stage (e.g., 'before', 'after', 'intermediate')
    
    Returns:
        Summary DataFrame
    """
    
    # Calculate errors
    df = df.copy()
    df[f'error_nm'] = df['spe'] - df['reference']
    df[f'abs_error_nm'] = np.abs(df['error_nm'])
    
    # Group by lab, optical path, and before/after
    summary_list = []
    
    for (key, optical_path, before_after), group in df.groupby(['key', 'optical_path', 'before_after']):
        # Overall statistics
        inliers = group[group['inlier_mask'] == True]
        
        summary_list.append({
            'lab': key,
            'optical_path': optical_path,
            'before_after': before_after,
            'laser_wl': group['laser_wl'].iloc[0] if 'laser_wl' in group.columns else np.nan,
            'n_peaks_total': len(group),
            'n_peaks_inliers': len(inliers),
            'inlier_ratio': len(inliers) / len(group) if len(group) > 0 else 0,
            
            # Error statistics (all peaks)
            'error_mean': group['error_nm'].mean(),
            'error_std': group['error_nm'].std(),
            'error_abs_mean': group['abs_error_nm'].mean(),
            'error_abs_median': group['abs_error_nm'].median(),
            'error_max': group['abs_error_nm'].max(),
            
            # Error statistics (inliers only)
            'error_mean_inliers': inliers['error_nm'].mean() if len(inliers) > 0 else np.nan,
            'error_std_inliers': inliers['error_nm'].std() if len(inliers) > 0 else np.nan,
            'error_abs_mean_inliers': inliers['abs_error_nm'].mean() if len(inliers) > 0 else np.nan,
        })
    
    summary_df = pd.DataFrame(summary_list)
    
    print("\n" + "="*100)
    print("PEAK MATCHING QUALITY SUMMARY")
    print("="*100)
    
    return summary_df


def compare_before_after_calibration(df, units="nm"):
    """
    Compare peak positions across calibration stages.
    Works with any number of before_after values.
    """
    
    df = df.copy()
    if 'error_nm' not in df.columns:
        df['error_nm'] = df['spe'] - df['reference']
    if 'abs_error_nm' not in df.columns:
        df['abs_error_nm'] = np.abs(df['error_nm'])
    
    print("\n" + "="*100)
    print("CALIBRATION STAGE COMPARISON")
    print("="*100)
    
    # Get all unique stages
    stages = sorted(df['before_after'].unique())
    print(f"Calibration stages found: {stages}")
    
    comparison_list = []
    
    for (key, optical_path), group in df.groupby(['key', 'optical_path']):
        row_data = {
            'lab': key,
            'optical_path': optical_path,
        }
        
        # For each stage, add statistics
        for stage in stages:
            stage_data = group[group['before_after'] == stage]
            stage_inliers = stage_data[stage_data['inlier_mask'] == True]
            
            row_data[f'n_peaks_{stage}'] = len(stage_inliers)
            row_data[f'error_mean_{stage}'] = stage_inliers['error_nm'].mean() if len(stage_inliers) > 0 else np.nan
            row_data[f'error_std_{stage}'] = stage_inliers['error_nm'].std() if len(stage_inliers) > 0 else np.nan
            row_data[f'abs_error_{stage}'] = stage_inliers['abs_error_nm'].mean() if len(stage_inliers) > 0 else np.nan
        
        # Calculate improvements between consecutive stages if there are exactly 2
        if len(stages) == 2:
            stage1, stage2 = stages[0], stages[1]
            abs_err_1 = row_data.get(f'abs_error_{stage1}', np.nan)
            abs_err_2 = row_data.get(f'abs_error_{stage2}', np.nan)
            
            if not np.isnan(abs_err_1) and not np.isnan(abs_err_2) and abs_err_1 > 0:
                row_data['error_improvement'] = abs_err_1 - abs_err_2
                row_data['error_ratio'] = abs_err_2 / abs_err_1
            else:
                row_data['error_improvement'] = np.nan
                row_data['error_ratio'] = np.nan
        
        comparison_list.append(row_data)
    
    comparison_df = pd.DataFrame(comparison_list)
    
    # Overall statistics
    if len(stages) == 2:
        print("\n" + "="*100)
        print("OVERALL CALIBRATION EFFECT")
        print("="*100)
        
        if 'error_improvement' in comparison_df.columns:
            print(f"Average absolute error improvement: {comparison_df['error_improvement'].mean():.4f} nm")
            print(f"Average error ratio (stage2/stage1): {comparison_df['error_ratio'].mean():.3f}")
            
            if comparison_df['error_ratio'].mean() < 1.0:
                print(f"✓ Calibration IMPROVED accuracy on average")
            else:
                print(f"✗ Calibration WORSENED accuracy on average")
    
    return comparison_df


def analyze_systematic_vs_random_errors(df, units="nm"):
    """
    Determine if errors are systematic (consistent across labs) or random.
    Works with any number of before_after values.
    """
    
    df = df.copy()
    if 'error_nm' not in df.columns:
        df['error_nm'] = df['spe'] - df['reference']
    
    print("\n" + "="*100)
    print("SYSTEMATIC vs RANDOM ERROR ANALYSIS")
    print("="*100)
    
    # Calculate mean error per lab/optical_path
    grouped = df[df['inlier_mask'] == True].groupby(['key', 'optical_path', 'before_after'])['error_nm'].agg(['mean', 'std', 'count'])
    
    # Get all unique stages
    stages = df['before_after'].unique()
    
    for stage in sorted(stages):
        if stage not in grouped.index.get_level_values('before_after'):
            continue
            
        subset = grouped.xs(stage, level='before_after')
        
        print(f"\nStage '{stage}':")
        print(f"  Mean error across all labs: {subset['mean'].mean():.4f} {units}")
        print(f"  Std dev of mean errors: {subset['mean'].std():.4f} {units}")
        print(f"  Within-lab std dev (avg): {subset['std'].mean():.4f} {units}")
        
        # Systematic vs random
        between_lab_std = subset['mean'].std()
        within_lab_std = subset['std'].mean()
        
        if between_lab_std < 0.1:
            print(f"  → SYSTEMATIC: All labs have similar mean error (~{subset['mean'].mean():.3f} {units})")
        elif between_lab_std < within_lab_std:
            print(f"  → MOSTLY SYSTEMATIC: Between-lab variation < within-lab variation")
        else:
            print(f"  → RANDOM: Each lab/path has different systematic error")
    
    return grouped


def plot_calibration_analysis(df, units="nm", output_path='calibration_analysis_comprehensive.png'):
    """
    Comprehensive visualization of calibration quality.
    Works with any number of before_after values.
    """
    
    df = df.copy()
    if 'error_nm' not in df.columns:
        df['error_nm'] = df['spe'] - df['reference']
    if 'abs_error_nm' not in df.columns:
        df['abs_error_nm'] = np.abs(df['error_nm'])
    
    # Only use inliers for cleaner plots
    df_inliers = df[df['inlier_mask'] == True].copy()
    df_inliers['lab_path'] = df_inliers['key'] + '_' + df_inliers['optical_path']
    
    # Get all unique stages
    stages = sorted(df_inliers['before_after'].unique())
    n_stages = len(stages)
    
    # one fixed color per stage (shared palette, assigned in stage order)
    stage_color_map = {stage: PALETTE[i % len(PALETTE)] for i, stage in enumerate(stages)}

    # Calculate number of pairwise comparison plots needed
    from itertools import combinations
    stage_pairs = list(combinations(stages, 2))
    n_pairs = len(stage_pairs)
    n_pairwise_plots = n_pairs * 2  # 2 plots per pair (improvement + scatter)
    
    # Calculate grid size
    # Row 0: 3 plots (error dist, calibration error, error vs wavelength)
    # Row 1: 1 plot spanning full width (systematic error)
    # Row 2: 2 plots + first pairwise plot (peak count spans 0:2, improvement at col 2)
    # Row 3+: remaining pairwise plots (3 per row)
    
    # After first pairwise plot at gs[2,2], remaining plots need space
    remaining_plots = n_pairwise_plots - 1  # -1 because first plot is at gs[2,2]
    additional_rows = (remaining_plots + 2) // 3  # Ceiling division, 3 plots per row
    
    n_rows = 3 + additional_rows
    
    # Size the figure from the number of labs/paths: rotated tick labels, the per-lab bars and the
    # long scatter legend need room, otherwise constrained layout squeezes the panels to thumbnails.
    n_labs = df_inliers['lab_path'].nunique()
    fig_width = float(np.clip(0.5 * n_labs + 6, 12, 20))
    row_heights = [4.2, 4.6, max(4.8, 0.24 * n_labs + 1.8)] + [4.4] * additional_rows

    fig = plt.figure(figsize=(fig_width, sum(row_heights)), layout="constrained")

    gs = fig.add_gridspec(n_rows, 3, height_ratios=row_heights, width_ratios=[1, 1, 1.15])

    # Plot 1: Error distribution for all stages
    ax1 = fig.add_subplot(gs[0, 0])
    for stage in stages:
        subset = df_inliers[df_inliers['before_after'] == stage]
        if len(subset) > 0:
            ax1.hist(subset['error_nm'], bins=50, alpha=0.7, 
                    label=stage, color=stage_color_map[stage], edgecolor='white', linewidth=0.3)
    ax1.axvline(0, color='black', linestyle='--', alpha=0.6, linewidth=1.0)
    ax1.set_xlabel(f'Error ({units})')
    ax1.set_ylabel('Count')
    ax1.set_title('Error Distribution by Stage')
    ax1.legend(loc='best')
    ax1.grid(True)
    
    # Plot 2: Absolute error by lab and stage
    ax2 = fig.add_subplot(gs[0, 1])
    
    lab_paths = sorted(df_inliers['lab_path'].unique())
    x = np.arange(len(lab_paths))
    width = 0.8 / n_stages
    
    for i, stage in enumerate(stages):
        stage_data = []
        for lab_path in lab_paths:
            subset = df_inliers[(df_inliers['lab_path'] == lab_path) & 
                               (df_inliers['before_after'] == stage)]
            if len(subset) > 0:
                stage_data.append(subset['abs_error_nm'].mean())
            else:
                stage_data.append(0)
        
        offset = (i - n_stages/2 + 0.5) * width
        ax2.bar(x + offset, stage_data, width, label=stage, 
               alpha=0.9, color=stage_color_map[stage], edgecolor='white', linewidth=0.3)
    
    ax2.set_xlabel('Lab_OpticalPath')
    ax2.set_ylabel(f'Mean Absolute Error ({units})')
    ax2.set_title('Calibration Error by Lab/Path')
    ax2.set_xticks(x)
    ax2.set_xticklabels(lab_paths, rotation=90, ha='center')
    ax2.legend(loc='best')
    ax2.grid(True, axis='y')
    ax2.margins(x=0.02)
    
    # Plot 3: Error vs reference wavelength
    ax3 = fig.add_subplot(gs[0, 2])
    markers = ['o', 's', '^', 'D', 'v', '<', '>', 'p', '*', 'h']
    for i, stage in enumerate(stages):
        subset = df_inliers[df_inliers['before_after'] == stage]
        if len(subset) > 0:
            ax3.scatter(subset['reference'], subset['error_nm'], 
                       alpha=0.6, s=22, marker=markers[i % len(markers)], 
                       label=stage, color=stage_color_map[stage], edgecolors='black', linewidths=0.3)
    ax3.axhline(0, color='black', linestyle='--', alpha=0.6, linewidth=1.0)
    ax3.set_xlabel(f'Reference ({units})')
    ax3.set_ylabel(f'Error ({units})')
    ax3.set_title(f'Error vs Reference')
    ax3.legend(loc='best')
    ax3.grid(True)
    
    # Plot 4: Mean error per lab (systematic offset)
    ax4 = fig.add_subplot(gs[1, :])
    
    all_labels_plot = []
    for i, stage in enumerate(stages):
        means = []
        stds = []
        labels_plot = []
        
        for lab_path in sorted(df_inliers['lab_path'].unique()):
            subset = df_inliers[(df_inliers['lab_path'] == lab_path) & 
                               (df_inliers['before_after'] == stage)]
            if len(subset) > 0:
                means.append(subset['error_nm'].mean())
                stds.append(subset['error_nm'].std())
                if i == 0:
                    labels_plot.append(lab_path)
        
        if len(means) > 0:
            x_pos = np.arange(len(means))
            offset = (i - n_stages/2 + 0.5) * 0.15
            
            ax4.errorbar(x_pos + offset, means, yerr=stds, fmt='o', markersize=5,
                        capsize=3, label=stage, color=stage_color_map[stage], 
                        alpha=0.9, linewidth=1.2, markeredgecolor='white', markeredgewidth=0.5)
            
            if i == 0:
                all_labels_plot = labels_plot
    
    if len(all_labels_plot) > 0:
        ax4.axhline(0, color='black', linestyle='--', alpha=0.6, linewidth=1.0)
        ax4.set_xlabel('Lab_OpticalPath')
        ax4.set_ylabel(f'Mean Error ± Std Dev ({units})')
        ax4.set_title('Systematic Error per Lab/Path')
        ax4.set_xticks(np.arange(len(all_labels_plot)))
        ax4.set_xticklabels(all_labels_plot, rotation=90, ha='center')
        ax4.legend(loc='best')
        ax4.grid(True)
        ax4.margins(x=0.02)
    
    # Plot 5: Peak count comparison (spanning 2 columns in row 2)
    ax5 = fig.add_subplot(gs[2, 0:2])
    
    lab_paths = sorted(df_inliers['lab_path'].unique())
    x = np.arange(len(lab_paths))
    width = 0.8 / n_stages
    
    for i, stage in enumerate(stages):
        counts = []
        for lab_path in lab_paths:
            count = len(df_inliers[(df_inliers['lab_path'] == lab_path) & 
                                   (df_inliers['before_after'] == stage)])
            counts.append(count)
        
        offset = (i - n_stages/2 + 0.5) * width
        ax5.bar(x + offset, counts, width, label=stage, 
               alpha=0.9, color=stage_color_map[stage], edgecolor='white', linewidth=0.3)
    
    ax5.set_xlabel('Lab_OpticalPath')
    ax5.set_ylabel('Number of Peaks')
    ax5.set_title('Peak Count by Stage')
    ax5.set_xticks(x)
    ax5.set_xticklabels(lab_paths, rotation=90, ha='center')
    ax5.legend(loc='best')
    ax5.grid(True, axis='y')
    ax5.margins(x=0.02)
    
    # Pairwise comparisons: Create 2 plots for each stage pair (improvement + scatter)
    print(f"\nGenerating {len(stage_pairs)} pairwise comparisons:")
    for pair_idx, (stage1, stage2) in enumerate(stage_pairs):
        print(f"  Pair {pair_idx}: {stage1} vs {stage2}")
        # Each pair gets 2 plots: improvement, scatter
        base_plot_idx = pair_idx * 2
        
        for plot_type in range(2):  # 0=improvement, 1=scatter

            plot_idx = base_plot_idx + plot_type
            
            # Calculate grid position
            if plot_idx == 0:
                row, col = 2, 2  # First plot at gs[2,2]
            elif plot_idx == 1:
                row, col = 3, 0  # Second plot at gs[3,0]
            else:
                # Subsequent pairs fill remaining cells
                actual_idx = plot_idx - 1
                row = 3 + (actual_idx // 3)
                col = actual_idx % 3
            
            plot_name = "Improvement" if plot_type == 0 else "Scatter"
            print(f"    {plot_name}: plot_idx={plot_idx} → gs[{row},{col}]")            
            if plot_type == 0:  # Improvement plot
                ax = fig.add_subplot(gs[row, col])
                
                improvements = []
                labels_imp = []
                
                for lab_path in sorted(df_inliers['lab_path'].unique()):
                    subset = df_inliers[df_inliers['lab_path'] == lab_path]
                    data1 = subset[subset['before_after'] == stage1]['abs_error_nm']
                    data2 = subset[subset['before_after'] == stage2]['abs_error_nm']
                    
                    if len(data1) > 0 and len(data2) > 0:
                        improvement = (data1.mean() - data2.mean()) / data1.mean() * 100
                        improvements.append(improvement)
                        labels_imp.append(lab_path)
                
                if len(improvements) > 0:
                    colors_bar = ['#06A77D' if x > 0 else '#E63946' for x in improvements]
                    ax.barh(range(len(improvements)), improvements, color=colors_bar, 
                           alpha=0.9, edgecolor='white', linewidth=0.3)
                    ax.axvline(0, color='black', linestyle='--', alpha=0.6, linewidth=1.0)
                    
                    ax.set_yticks(range(len(labels_imp)))
                    ax.set_yticklabels(labels_imp, fontsize=8)
                    ax.set_xlabel('Improvement (%)')
                    ax.tick_params(axis='x', labelsize=9)
                    
                    ax.set_title(f'Improvement: {stage1} → {stage2}')
                    ax.grid(True, axis='x')
                    ax.margins(y=0.02)
                    
                    for i, val in enumerate(improvements):
                        if abs(val) > 5:
                            ax.text(val, i, f' {val:.1f}%', 
                                   va='center', ha='left' if val > 0 else 'right',
                                   fontsize=7)
            
            else:  # plot_type == 1: Scatter plot
                ax = fig.add_subplot(gs[row, col])
                
                lab_paths_sorted = sorted(df_inliers['lab_path'].unique())
                many_labs = len(lab_paths_sorted) > 6
                lab_colors = plt.cm.Set3(np.linspace(0, 1, len(lab_paths_sorted)))
                points = []

                for idx, lab_path in enumerate(lab_paths_sorted):
                    subset = df_inliers[df_inliers['lab_path'] == lab_path]
                    data1 = subset[subset['before_after'] == stage1]['abs_error_nm'].mean()
                    data2 = subset[subset['before_after'] == stage2]['abs_error_nm'].mean()

                    if not np.isnan(data1) and not np.isnan(data2):
                        points.append((lab_path, data1, data2))
                        if many_labs:  # one color, no legend: the labs are named by the bar chart
                            ax.scatter(data1, data2, s=28, alpha=0.85, color=COLORS["measured"],
                                       edgecolors='white', linewidths=0.5)
                        else:
                            ax.scatter(data1, data2, s=60, alpha=0.85,
                                       label=lab_path, color=lab_colors[idx],
                                       edgecolors='white', linewidths=0.6)

                if len(ax.collections) > 0:
                    max_val = max(ax.get_xlim()[1], ax.get_ylim()[1])
                    ax.plot([0, max_val], [0, max_val], 'k--', alpha=0.6, linewidth=1.0, label='No change')

                if many_labs and points:
                    # name only the points that matter: the 3 largest remaining errors and any that got worse
                    by_after = sorted(points, key=lambda t: t[2], reverse=True)[:3]
                    worse = [t for t in points if t[2] > t[1]]
                    for lab_path, d1, d2 in {t[0]: t for t in by_after + worse}.values():
                        ax.annotate(lab_path, (d1, d2), xytext=(4, 4), textcoords='offset points', fontsize=7)

                ax.set_xlabel(f'{stage1} Error ({units})')
                ax.set_ylabel(f'{stage2} Error ({units})')
                ax.set_title(f'{stage1} vs {stage2}')

                if not many_labs:
                    ax.legend(fontsize=8, loc='best', framealpha=0.9)

                ax.grid(True)
    
    plt.savefig(output_path, bbox_inches='tight')
    print(f"\n📊 Saved: {os.path.relpath(output_path)}")

    return fig


def _path_order(lab_path):
    """P6_0701_OP3 before P6_01001_OP1: participant number, instrument, optical path."""
    digits = re.sub(r"\D", "", lab_path.split("_")[1])
    return int(digits[:-2] or 0), int(digits[-2:] or 0), lab_path


def plot_peak_stability_across_providers(df, units="nm", before_after=None):
    """
    Per reference peak, show how the detected/fitted position varies across
    providers (key + optical_path), to check whether individual peaks
    (e.g. specific Polystyrene lines) are stable across labs/instruments.

    Args:
        df: matched_peaks-style DataFrame (see analyze_peak_matching_quality
            for expected columns).
        units: unit label used on axes ("nm" or "cm-1").
        before_after: which calibration stage to plot. Defaults to the last
            stage (sorted), typically the fully calibrated one.

    Returns:
        (fig, summary_df) where summary_df has one row per
        (reference, key, optical_path) with mean/std of the detected position
        and error, restricted to inliers.
    """
    df = df.copy()
    if 'error_nm' not in df.columns:
        df['error_nm'] = df['spe'] - df['reference']

    if before_after is None:
        before_after = sorted(df['before_after'].unique())[-1]

    df = df[(df['before_after'] == before_after) & (df['inlier_mask'] == True)].copy()
    df['lab_path'] = df['key'] + '_' + df['optical_path']

    references = sorted(df['reference'].unique())
    lab_paths = sorted(df['lab_path'].unique())

    summary_list = []
    for reference in references:
        for lab_path in lab_paths:
            subset = df[(df['reference'] == reference) & (df['lab_path'] == lab_path)]
            if len(subset) == 0:
                continue
            summary_list.append({
                'reference': reference,
                'lab_path': lab_path,
                'n': len(subset),
                'spe_mean': subset['spe'].mean(),
                'spe_std': subset['spe'].std(),
                'error_mean': subset['error_nm'].mean(),
                'error_std': subset['error_nm'].std(),
            })
    summary_df = pd.DataFrame(summary_list)

    # the neon lines differ between the lasers, the bands of a sample do not
    lasers = df.drop_duplicates('lab_path').set_index('lab_path')['laser_wl'].astype(int)
    groups = [[wl] for wl in sorted(lasers.unique())] if units == "nm" else [sorted(lasers.unique())]
    tables = []
    for group in groups:
        rows = sorted((path for path in lab_paths if lasers[path] in group), key=lambda path: (lasers[path], _path_order(path)))
        table = summary_df.pivot(index='lab_path', columns='reference', values='error_mean').loc[rows]
        tables.append((group, table.dropna(axis=1, how='all')))

    # a few large errors must not make all others look the same: the colour ends at the 95 % point
    limit = float(np.nanquantile(summary_df['error_mean'].abs(), 0.95)) or 1.0
    heights = [len(table) + 3 for _, table in tables]
    fig, axes = plt.subplots(len(tables), 1, figsize=(10.8, 0.24 * sum(heights) + 1), squeeze=False,
                             height_ratios=heights, layout="constrained")
    unit = "cm⁻¹" if units == "cm-1" else units
    decimals = 1 if units == "cm-1" else 2
    for ax, (group, table) in zip(axes[:, 0], tables):
        image = ax.pcolormesh(np.ma.masked_invalid(table.to_numpy(dtype=float)), cmap="RdBu_r", vmin=-limit, vmax=limit,
                              edgecolors="white", linewidth=0.8)
        for (row, column), value in np.ndenumerate(table.to_numpy(dtype=float)):
            if np.isfinite(value):
                ax.text(column + 0.5, row + 0.5, f"{round(value, decimals) + 0.0:.{decimals}f}".replace("-", "−"), ha="center", va="center",
                        fontsize=7 if table.shape[1] <= 20 else 5.5,
                        color="white" if abs(value) > 0.6 * limit else "#191919")
        ax.set_yticks(np.arange(len(table)) + 0.5, [f"{path.replace('_OP', ' OP').replace('_SSL', ' SSL')}, {lasers[path]} nm"
                                                    for path in table.index], fontsize=7)
        ax.set_xticks(np.arange(table.shape[1]) + 0.5, [f"{reference:.{decimals}f}" for reference in table.columns],
                      rotation=90 if table.shape[1] > 12 else 0, fontsize=7)
        ax.tick_params(length=0)
        ax.invert_yaxis()
        ax.grid(False)
        ax.spines[:].set_visible(False)
        ax.set_xlabel(f"Reference peak / {unit}")
        if len(tables) > 1:
            ax.set_title(f"{group[0]} nm laser")
    fig.colorbar(image, ax=axes[:, 0].tolist(), extend="both", shrink=0.6, aspect=30,
                 label=f"Measured − reference / {unit}")
    fig.suptitle(f'Error of each reference peak after calibration ({before_after}); empty: not matched')

    return fig, summary_df

