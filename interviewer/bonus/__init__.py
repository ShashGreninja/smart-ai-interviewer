"""Bonus: from a job description to verified public candidates.

jd_check   refuse a vague job description, or split it into must-have and nice-to-have
github     search public GitHub repositories that match the must-haves (REST API, rate-limited)
verify     check each found repository's public history the same way the interviewer checks a resume project

This package is the only part of the solution that uses the internet. The interview itself
(the Copilot) never imports it.
"""
