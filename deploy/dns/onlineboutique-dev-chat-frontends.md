# Permanent chat URLs on `onlineboutique-dev.net`

| Hostname | Region | CloudFront | Origin (NLB) |
|----------|--------|------------|--------------|
| https://us2.onlineboutique-dev.net/ | US2 (Team A) | `E1VBMPIECKTXZL` → `d3229fll17jh99.cloudfront.net` | `a96fc57c7420f4677b917fd271cf8621-7c2e0c960c4f6d58.elb.us-west-2.amazonaws.com` |
| https://eu1.onlineboutique-dev.net/ | EU1 (Team B) | `E364OVBN4MLRE3` → `dtbpitwup3mx1.cloudfront.net` | `aab1113192df94d94adcf841f4ea8e07-c1fb9699e398e1b0.elb.us-west-2.amazonaws.com` |

- ACM cert (us-east-1, CloudFront): `arn:aws:acm:us-east-1:827602716714:certificate/cd7cafd2-7dc4-44ba-acba-85cfb12ee717`
- Route53 zone: `Z02636563L5D0GL86199O` (`onlineboutique-dev.net.`)
- Apex `https://onlineboutique-dev.net/` is unchanged (Online Boutique shop ALB).

Viewer HTTPS terminates at CloudFront; origin fetch to the chat NLBs is HTTP :80.

**IPv6:** disabled on these distributions / no Route53 `AAAA` aliases — some client networks resolve AAAA but cannot connect to CloudFront over IPv6 (browser fails while `nslookup` A looks fine).

## Who publishes these URLs?

Only the **default** dual-stack deploy on **coralogixDemo** (`npm run deploy:eks` / `scripts/deploy-eks-ai-agent-sim.sh` when the kubectl context contains `coralogixDemo`). That script sets `PUBLIC_URL_TEAM_A` / `PUBLIC_URL_TEAM_B` on the URL-logger CronJob.

Other clusters (e.g. **NvidaAITest** via `npm run deploy:eks:nvidaaitest`) leave those env vars unset and log raw LoadBalancer `http://…elb…` URLs.
