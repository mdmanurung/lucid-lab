#!/usr/bin/env Rscript
# Monte Carlo power and convergence simulation for Study C and 2-arm Track R.
#
# Execution status: UNVERIFIED_LOCALLY (Rscript and lme4 were not installed in
# the authoring environment; do NOT treat any numbers as verified until run in
# an R environment with lme4 >= 1.1 and optionally logistf).
#
# Study C design (tests/eval/protocol/human/protocol.md):
#   - N = 12 confirmatory participants (3 per crossover sequence)
#   - 8 scenarios total in 2 matched sets (X, Y): 6 defect scenarios + 2 controls
#   - Primary confirmatory model on the 6 defect scenarios (N * 6 = 72 obs/rep):
#       lme4::glmer(caught ~ condition + period + (1 | participant) + (1 | scenario),
#                   family = binomial(link = "logit"), nAGQ = 1)
#   - Pre-registered fallback when glmer fails to converge or hits a singular fit
#     (lme4::isSingular(fit)):
#       1) Firth penalized logistic regression (logistf::logistf, if installed)
#       2) Paired participant-level catch-proportion difference t-test + exact
#          continuity-corrected McNemar test (stats::mcnemar.test(..., correct = TRUE))
#
# Track R design (2-arm mycelium_extra vs mycelium):
#   - Paired defect scenarios (default 10 defect scenarios across splits, or 5 per split)
#     with T odd trials per scenario (default T = 5), reduced to per-scenario majority
#     detection and tested via stats::mcnemar.test(..., correct = TRUE) and exact
#     binomial McNemar test on discordant pairs.
#
# Usage:
#   Rscript --vanilla tests/eval/sim_glmer.R \
#     --reps=1500 --seed=20261226 --n-participants=12 --n-scenarios=8 \
#     --n-defects=6 --p0=0.35 --p1=0.70 --sd-participant=0.5 --sd-scenario=0.5 \
#     --alpha=0.05 --mode=both --track-r-scenarios=10 --track-r-trials=5 \
#     --out=/tmp/sim_glmer_results.json

parse_args <- function(argv) {
  cfg <- list(
    reps = 1500L,
    seed = 20261226L,
    n_participants = 12L,
    n_scenarios = 8L,
    n_defects = 6L,
    p0 = 0.35,
    p1 = 0.70,
    sd_participant = 0.50,
    sd_scenario = 0.50,
    period_log_or = 0.0,
    alpha = 0.05,
    mode = "both",
    track_r_scenarios = 10L,
    track_r_trials = 5L,
    out = ""
  )
  for (arg in argv) {
    if (arg %in% c("-h", "--help")) {
      cat("Usage: Rscript --vanilla tests/eval/sim_glmer.R [options]\n")
      cat("Options:\n")
      cat("  --reps=1500              Monte Carlo replications\n")
      cat("  --seed=20261226          PRNG seed\n")
      cat("  --n-participants=12      Study C confirmatory participants (multiple of 4)\n")
      cat("  --n-scenarios=8          Total scenarios (defects + controls)\n")
      cat("  --n-defects=6            Defect scenarios included in primary glmer\n")
      cat("  --p0=0.35                Baseline catch probability (comparator arm)\n")
      cat("  --p1=0.70                Treatment catch probability (Extra arm)\n")
      cat("  --sd-participant=0.50    Random intercept SD for participant (log-odds)\n")
      cat("  --sd-scenario=0.50       Random intercept SD for scenario (log-odds)\n")
      cat("  --period-log-or=0.0      Period fixed effect on log-odds scale\n")
      cat("  --alpha=0.05             Two-sided significance level\n")
      cat("  --mode=both              study_c | track_r | both\n")
      cat("  --track-r-scenarios=10   Number of paired defect scenarios for Track R\n")
      cat("  --track-r-trials=5       Odd trials per scenario for Track R majority\n")
      cat("  --out=PATH               Optional JSON output path\n")
      quit(save = "no", status = 0L)
    }
    if (!grepl("^--[a-z0-9-]+=", arg)) {
      stop(sprintf("Unrecognized argument: %s", arg))
    }
    kv <- strsplit(sub("^--", "", arg), "=", fixed = TRUE)[[1]]
    key <- gsub("-", "_", kv[1])
    val <- kv[2]
    if (!key %in% names(cfg)) {
      stop(sprintf("Unknown option: --%s", kv[1]))
    }
    if (key %in% c("reps", "seed", "n_participants", "n_scenarios", "n_defects",
                   "track_r_scenarios", "track_r_trials")) {
      cfg[[key]] <- as.integer(val)
    } else if (key %in% c("p0", "p1", "sd_participant", "sd_scenario",
                          "period_log_or", "alpha")) {
      cfg[[key]] <- as.numeric(val)
    } else {
      cfg[[key]] <- val
    }
  }
  if (cfg$reps < 1L) stop("--reps must be >= 1")
  if (cfg$n_participants < 4L || cfg$n_participants %% 4L != 0L) {
    stop("--n-participants must be a positive multiple of 4 (4 crossover sequences)")
  }
  if (cfg$n_defects < 2L || cfg$n_defects %% 2L != 0L || cfg$n_defects > cfg$n_scenarios) {
    stop("--n-defects must be an even integer in [2, n_scenarios]")
  }
  if (!cfg$mode %in% c("study_c", "track_r", "both")) {
    stop("--mode must be one of: study_c, track_r, both")
  }
  if (cfg$track_r_trials < 1L || cfg$track_r_trials %% 2L == 0L) {
    stop("--track-r-trials must be a positive odd integer")
  }
  cfg
}

logit <- function(p) log(p / (1.0 - p))
inv_logit <- function(x) 1.0 / (1.0 + exp(-x))

build_study_c_design <- function(n_participants, n_defects) {
  # Four balanced crossover sequences crossing condition order (E/P) with set (X/Y):
  #   Seq 1: Period 1 = (E, X), Period 2 = (P, Y)
  #   Seq 2: Period 1 = (E, Y), Period 2 = (P, X)
  #   Seq 3: Period 1 = (P, X), Period 2 = (E, Y)
  #   Seq 4: Period 1 = (P, Y), Period 2 = (E, X)
  half <- n_defects %/% 2L
  set_x <- seq_len(half)
  set_y <- seq.int(half + 1L, n_defects)
  rows <- vector("list", n_participants * n_defects)
  idx <- 1L
  for (p in seq_len(n_participants)) {
    seq_id <- ((p - 1L) %% 4L) + 1L
    if (seq_id == 1L) {
      s1 <- list(cond = 1L, sc = set_x); s2 <- list(cond = 0L, sc = set_y)
    } else if (seq_id == 2L) {
      s1 <- list(cond = 1L, sc = set_y); s2 <- list(cond = 0L, sc = set_x)
    } else if (seq_id == 3L) {
      s1 <- list(cond = 0L, sc = set_x); s2 <- list(cond = 1L, sc = set_y)
    } else {
      s1 <- list(cond = 0L, sc = set_y); s2 <- list(cond = 1L, sc = set_x)
    }
    for (sc in s1$sc) {
      rows[[idx]] <- data.frame(participant = p, scenario = sc,
                                condition = s1$cond, period = 0L)
      idx <- idx + 1L
    }
    for (sc in s2$sc) {
      rows[[idx]] <- data.frame(participant = p, scenario = sc,
                                condition = s2$cond, period = 1L)
      idx <- idx + 1L
    }
  }
  df <- do.call(rbind, rows)
  df$participant <- factor(df$participant)
  df$scenario <- factor(df$scenario)
  df
}

exact_mcnemar_p <- function(b, c_cnt) {
  n <- b + c_cnt
  if (n == 0L) return(1.0)
  k <- min(b, c_cnt)
  min(1.0, 2.0 * stats::pbinom(k, size = n, prob = 0.5))
}

fit_study_c_fallback <- function(df, has_logistf) {
  # Pre-registered fallback when glmer hits singular fit or non-convergence:
  # 1) Firth penalized logistic regression (logistf) if available
  # 2) Paired participant-level catch-proportion difference t-test
  firth_p <- NA_real_
  firth_est <- NA_real_
  if (has_logistf) {
    fit_f <- tryCatch(
      suppressWarnings(
        logistf::logistf(caught ~ condition + period, data = df)
      ),
      error = function(e) NULL
    )
    if (!is.null(fit_f) && "condition" %in% names(fit_f$coefficients)) {
      firth_est <- unname(fit_f$coefficients["condition"])
      firth_p <- unname(fit_f$prob["condition"])
    }
  }

  # Paired participant-level summary (always defined, zero separation failure)
  p_ids <- levels(df$participant)
  diffs <- numeric(length(p_ids))
  for (i in seq_along(p_ids)) {
    sub <- df[df$participant == p_ids[i], , drop = FALSE]
    diffs[i] <- mean(sub$caught[sub$condition == 1L]) - mean(sub$caught[sub$condition == 0L])
  }
  if (stats::sd(diffs) == 0) {
    paired_p <- if (mean(diffs) == 0) 1.0 else 0.0
  } else {
    paired_p <- stats::t.test(diffs, mu = 0)$p.value
  }

  p_val <- if (!is.na(firth_p)) firth_p else paired_p
  est <- if (!is.na(firth_est)) firth_est else mean(diffs)
  list(
    method = if (!is.na(firth_p)) "firth_logistf" else "paired_t",
    estimate = est,
    p_value = p_val,
    paired_t_p = paired_p,
    firth_p = firth_p
  )
}

run_study_c_sim <- function(cfg) {
  if (!requireNamespace("lme4", quietly = TRUE)) {
    stop("Package 'lme4' is required to run Study C glmer simulation.")
  }
  has_logistf <- requireNamespace("logistf", quietly = TRUE)
  design <- build_study_c_design(cfg$n_participants, cfg$n_defects)

  beta0 <- logit(cfg$p0)
  beta1 <- logit(cfg$p1) - beta0

  n_converged <- 0L
  n_singular <- 0L
  n_nonconv <- 0L
  n_fallback <- 0L
  n_glmer_sig <- 0L
  n_fallback_sig <- 0L
  n_combined_sig <- 0L
  n_paired_t_sig <- 0L

  for (r in seq_len(cfg$reps)) {
    u_part <- stats::rnorm(cfg$n_participants, mean = 0, sd = cfg$sd_participant)
    u_scen <- stats::rnorm(cfg$n_defects, mean = 0, sd = cfg$sd_scenario)
    eta <- beta0 +
      beta1 * design$condition +
      cfg$period_log_or * design$period +
      u_part[as.integer(design$participant)] +
      u_scen[as.integer(design$scenario)]
    df <- design
    df$caught <- stats::rbinom(nrow(df), size = 1L, prob = inv_logit(eta))

    fit_warnings <- character(0)
    fit <- tryCatch(
      withCallingHandlers(
        lme4::glmer(
          caught ~ condition + period + (1 | participant) + (1 | scenario),
          data = df,
          family = stats::binomial(link = "logit"),
          nAGQ = 1L
        ),
        warning = function(w) {
          fit_warnings <<- c(fit_warnings, conditionMessage(w))
          invokeRestart("muffleWarning")
        }
      ),
      error = function(e) NULL
    )

    is_sing <- FALSE
    has_conv_issue <- is.null(fit)
    if (!is.null(fit)) {
      is_sing <- isTRUE(lme4::isSingular(fit, tol = 1e-4))
      conv_msgs <- fit@optinfo$conv$lme4$messages
      if (!is.null(conv_msgs) && length(conv_msgs) > 0L) {
        has_conv_issue <- TRUE
      }
      if (any(grepl("converge|degenerate|singular|rank", fit_warnings, ignore.case = TRUE))) {
        if (!is_sing) has_conv_issue <- TRUE
      }
    }

    fb <- fit_study_c_fallback(df, has_logistf)
    if (!is.na(fb$paired_t_p) && fb$paired_t_p < cfg$alpha) {
      n_paired_t_sig <- n_paired_t_sig + 1L
    }

    if (!is.null(fit) && !is_sing && !has_conv_issue) {
      n_converged <- n_converged + 1L
      coefs <- summary(fit)$coefficients
      p_val <- unname(coefs["condition", "Pr(>|z|)"])
      if (!is.na(p_val) && p_val < cfg$alpha) {
        n_glmer_sig <- n_glmer_sig + 1L
        n_combined_sig <- n_combined_sig + 1L
      }
    } else {
      if (is_sing) n_singular <- n_singular + 1L
      if (has_conv_issue) n_nonconv <- n_nonconv + 1L
      n_fallback <- n_fallback + 1L
      if (!is.na(fb$p_value) && fb$p_value < cfg$alpha) {
        n_fallback_sig <- n_fallback_sig + 1L
        n_combined_sig <- n_combined_sig + 1L
      }
    }
  }

  list(
    design = list(
      n_participants = cfg$n_participants,
      n_scenarios = cfg$n_scenarios,
      n_defects = cfg$n_defects,
      obs_per_rep = cfg$n_participants * cfg$n_defects,
      p0 = cfg$p0,
      p1 = cfg$p1,
      sd_participant = cfg$sd_participant,
      sd_scenario = cfg$sd_scenario,
      alpha = cfg$alpha,
      nAGQ = 1L,
      has_logistf = has_logistf
    ),
    reps = cfg$reps,
    converged_rate = n_converged / cfg$reps,
    singular_rate = n_singular / cfg$reps,
    nonconverged_rate = n_nonconv / cfg$reps,
    fallback_rate = n_fallback / cfg$reps,
    glmer_power_given_converged = if (n_converged > 0L) n_glmer_sig / n_converged else NA_real_,
    fallback_power_given_fallback = if (n_fallback > 0L) n_fallback_sig / n_fallback else NA_real_,
    combined_power = n_combined_sig / cfg$reps,
    paired_t_power = n_paired_t_sig / cfg$reps
  )
}

run_track_r_sim <- function(cfg) {
  # 2-arm Track R (mycelium_extra vs mycelium) paired defect scenarios:
  # Each scenario has T odd trials per arm; scenario-level majority detection
  # yields paired binary outcomes tested via McNemar (continuity-corrected + exact).
  n_sc <- cfg$track_r_scenarios
  n_tr <- cfg$track_r_trials
  maj <- (n_tr %/% 2L) + 1L
  beta0 <- logit(cfg$p0)
  beta1 <- logit(cfg$p1) - beta0

  n_cc_sig <- 0L
  n_exact_sig <- 0L
  mean_diffs <- numeric(cfg$reps)

  for (r in seq_len(cfg$reps)) {
    u_sc <- stats::rnorm(n_sc, mean = 0, sd = cfg$sd_scenario)
    p_a <- inv_logit(beta0 + beta1 + u_sc)
    p_b <- inv_logit(beta0 + u_sc)
    det_a <- stats::rbinom(n_sc, size = n_tr, prob = p_a) >= maj
    det_b <- stats::rbinom(n_sc, size = n_tr, prob = p_b) >= maj

    b_disc <- sum(det_a & !det_b)
    c_disc <- sum(!det_a & det_b)
    mean_diffs[r] <- mean(det_a) - mean(det_b)

    if ((b_disc + c_disc) > 0L) {
      tbl <- matrix(c(
        sum(det_a & det_b), b_disc,
        c_disc, sum(!det_a & !det_b)
      ), nrow = 2L, byrow = TRUE)
      cc_p <- stats::mcnemar.test(tbl, correct = TRUE)$p.value
      ex_p <- exact_mcnemar_p(b_disc, c_disc)
    } else {
      cc_p <- 1.0
      ex_p <- 1.0
    }
    if (!is.na(cc_p) && cc_p < cfg$alpha) n_cc_sig <- n_cc_sig + 1L
    if (!is.na(ex_p) && ex_p < cfg$alpha) n_exact_sig <- n_exact_sig + 1L
  }

  list(
    design = list(
      n_scenarios = n_sc,
      trials_per_scenario = n_tr,
      p0 = cfg$p0,
      p1 = cfg$p1,
      sd_scenario = cfg$sd_scenario,
      alpha = cfg$alpha
    ),
    reps = cfg$reps,
    mcnemar_cc_power = n_cc_sig / cfg$reps,
    mcnemar_exact_power = n_exact_sig / cfg$reps,
    mean_paired_diff = mean(mean_diffs)
  )
}

to_json_scalar <- function(x) {
  if (is.null(x) || (length(x) == 1L && is.na(x))) return("null")
  if (is.logical(x)) return(if (isTRUE(x)) "true" else "false")
  if (is.numeric(x)) return(formatC(x, digits = 6, format = "g"))
  paste0("\"", gsub("\"", "\\\\\"", as.character(x)), "\"")
}

to_json <- function(obj, indent = 0L) {
  pad <- paste(rep("  ", indent), collapse = "")
  if (is.list(obj)) {
    nms <- names(obj)
    parts <- vapply(seq_along(obj), function(i) {
      paste0(pad, "  \"", nms[i], "\": ", to_json(obj[[i]], indent + 1L))
    }, character(1L))
    return(paste0("{\n", paste(parts, collapse = ",\n"), "\n", pad, "}"))
  }
  to_json_scalar(obj)
}

main <- function() {
  cfg <- parse_args(commandArgs(trailingOnly = TRUE))
  set.seed(cfg$seed)
  res <- list(
    schema = "mx-eval-sim-glmer/1",
    seed = cfg$seed,
    mode = cfg$mode
  )
  if (cfg$mode %in% c("study_c", "both")) {
    res$study_c <- run_study_c_sim(cfg)
  }
  if (cfg$mode %in% c("track_r", "both")) {
    res$track_r <- run_track_r_sim(cfg)
  }
  json_text <- to_json(res)
  cat(json_text, "\n", sep = "")
  if (nzchar(cfg$out)) {
    writeLines(json_text, con = cfg$out)
  }
}

if (sys.nframe() == 0L) {
  main()
}
