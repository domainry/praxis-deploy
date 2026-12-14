# Praxis Runtime cluster isolation profiles

`control.runtime.kubernetes.clusterIsolationProfile` is a deployment attestation, not a free-form label. Praxis Control accepts only the profiles listed below and schedules Runtime Pods only onto nodes carrying:

```text
praxis.io.node-restriction.kubernetes.io/cluster-isolation-profile=<profile>
```

The label is meaningful only when the Kubernetes control plane uses the Node authorizer and enables the NodeRestriction admission plugin. The label must be applied by trusted cluster provisioning after all profile checks pass; a kubelet, DaemonSet, or Praxis workload must never receive permission to apply it. Kubernetes reserves the `node-restriction.kubernetes.io` label namespace for this workload-isolation purpose.

Praxis Helm does not create provider node pools or RuntimeClasses. Those resources have provider-specific lifecycle and must be created and verified by cluster IaC before the Praxis release is installed.

`control.runtime.kubernetes.egressBrokerClusterIP` must reserve one otherwise-unused RFC1918 IPv4 address from the cluster Service CIDR. Helm rejects public, IPv6, link-local, metadata, and fabric addresses, assigns the exact private address to the `praxis-egress` Service, and Control writes it into Runtime proxy variables. Runtime Pods use `dnsPolicy: None`, a loopback-only resolver, and a NetworkPolicy with no port 53 rule; only the external Egress Broker resolves approved Provider destinations. This fixed address is intentional: using the Service DNS name would reopen a general CoreDNS path that arbitrary user code could abuse for DNS exfiltration.

## Accepted profiles

### `aws-eks-vpc-cni-imdsv2-hop1`

All conditions are required:

- dedicated Linux EKS node pool;
- Amazon VPC CNI network policy support enabled with `NETWORK_POLICY_ENFORCING_MODE=strict`, so a new Pod starts default-deny rather than having an allow window;
- node launch template requires IMDSv2 and sets the response hop limit to `1`;
- configured RuntimeClass is backed by a sandbox runtime such as gVisor or Kata; `default`, `native`, and `runc` are rejected;
- Runtime ServiceAccount has no IRSA or EKS Pod Identity association.

References: [Amazon EKS network policy](https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy-configure.html), [Amazon EKS IMDS guidance](https://docs.aws.amazon.com/eks/latest/best-practices/identity-and-access-management.html).

### `gke-dataplane-v2-workload-identity`

All conditions are required:

- dedicated Linux GKE Standard node pool with GKE Dataplane V2 and Workload Identity Federation enabled;
- the node pool uses the GKE metadata server; the Runtime Kubernetes ServiceAccount has no IAM grant or IAM ServiceAccount binding;
- Runtime Pods use the `gvisor` or `microvm` RuntimeClass;
- Runtime NetworkPolicy does not allow `169.254.169.254:80`; only workloads that intentionally use Workload Identity Federation may receive that exception.

References: [GKE Workload Identity Federation](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/workload-identity), [GKE network policy and metadata server](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/network-policy), [GKE Sandbox](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/sandbox-pods).

### `azure-aks-cilium-imds-restriction`

All conditions are required:

- dedicated Linux AKS node pool using Azure CNI Powered by Cilium;
- AKS IMDS restriction is enabled and every node in the pool has been reimaged after enabling it;
- Runtime Pods use the GA `kata-vm-isolation` RuntimeClass;
- Runtime ServiceAccount has no Azure Workload Identity federation, and Runtime NetworkPolicy does not allow `169.254.169.254` or `168.63.129.16`.

AKS IMDS restriction is currently documented as Preview and has incompatible add-ons. Production enablement therefore requires an explicit platform risk decision in addition to the technical checks.

References: [AKS IMDS restriction](https://learn.microsoft.com/en-us/azure/aks/imds-restriction), [AKS network policy](https://learn.microsoft.com/azure/aks/use-network-policies), [AKS Pod sandboxing](https://learn.microsoft.com/en-us/azure/aks/use-pod-sandboxing).

## Required evidence before labeling a node pool

Cluster IaC and release automation must retain evidence for every node pool:

1. Node authorizer and NodeRestriction are active.
2. The selected CNI enforces both ingress and egress NetworkPolicy, including default-deny during Pod startup.
3. A probe Pod using the Runtime ServiceAccount cannot reach cloud metadata addresses or obtain cloud credentials.
4. A probe Pod using the configured RuntimeClass is observed externally with that RuntimeClass and cannot access the host kernel boundary expected to be isolated.
5. The Runtime ServiceAccount has no cloud workload-identity binding.
6. Only after checks 1–5 pass, trusted IaC applies the protected profile label and the dedicated Runtime taint.

The Helm value and protected node label select an already verified environment. They do not replace the provider configuration or these probes.
