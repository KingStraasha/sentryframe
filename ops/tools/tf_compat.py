"""Compat shims so recognize-anything's vendored BERT imports under transformers 5.x.

The repo's ram/models/bert.py is a fork of transformers 4.2x and imports three
helpers that transformers 5 moved or dropped. Behaviour matches the 4.x source;
RAM's tagging path runs with chunk_size_feed_forward=0 and never prunes heads.
"""
import torch
import torch.nn as nn


def apply_chunking_to_forward(forward_fn, chunk_size, chunk_dim, *input_tensors):
    if chunk_size is not None and chunk_size > 0:
        assert input_tensors and chunk_dim < input_tensors[0].dim(), "Cannot chunk along a dimension"
        tensors = [tensor.chunk(chunk_size, dim=chunk_dim) for tensor in input_tensors]
        outputs = [forward_fn(*chunk) for chunk in zip(*tensors)]
        return torch.cat(outputs, dim=chunk_dim)
    return forward_fn(*input_tensors)


def find_pruneable_heads_and_indices(heads, n_heads, head_size, already_pruned_heads):
    mask = torch.ones(n_heads, head_size)
    heads = set(heads) - already_pruned_heads
    for head in heads:
        head = head - sum(1 if h < head else 0 for h in already_pruned_heads)
        mask[head] = 0
    mask = mask.view(-1).contiguous().eq(1)
    return heads, torch.arange(len(mask))[mask].long()


def prune_linear_layer(layer, index, dim=0):
    index = index.to(layer.weight.device)
    weight = layer.weight.index_select(dim, index).clone().detach()
    if layer.bias is not None:
        if dim == 1:
            bias = layer.bias.clone().detach()
        else:
            bias = layer.bias[index].clone().detach()
    new_size = list(layer.weight.size())
    new_size[dim] = len(index)
    new_layer = nn.Linear(new_size[1], new_size[0], bias=layer.bias is not None).to(layer.weight.device)
    new_layer.weight.requires_grad = False
    new_layer.weight.copy_(weight)
    if layer.bias is not None:
        new_layer.bias.requires_grad = False
        new_layer.bias.copy_(bias)
    return new_layer


def install():
    import transformers.modeling_utils as mu
    for name, value in (("apply_chunking_to_forward", apply_chunking_to_forward),
                        ("find_pruneable_heads_and_indices", find_pruneable_heads_and_indices),
                        ("prune_linear_layer", prune_linear_layer)):
        if not hasattr(mu, name):
            setattr(mu, name, value)

    # transformers 5 dropped this convenience property (4.x: convert the tokens).
    from transformers.tokenization_utils_base import PreTrainedTokenizerBase
    if not hasattr(PreTrainedTokenizerBase, "additional_special_tokens_ids"):
        PreTrainedTokenizerBase.additional_special_tokens_ids = property(
            lambda self: self.convert_tokens_to_ids(self.additional_special_tokens))

    # transformers 5 removed all_tied_weights_keys and the mask helpers the
    # vendored BERT calls; restore the 4.x semantics.
    from transformers.modeling_utils import PreTrainedModel
    if not hasattr(PreTrainedModel, "all_tied_weights_keys"):
        PreTrainedModel.all_tied_weights_keys = property(lambda self: {})

    def invert_attention_mask(self, encoder_attention_mask):
        if encoder_attention_mask.dim() == 3:
            extended = encoder_attention_mask[:, None, :, :]
        else:
            extended = encoder_attention_mask[:, None, None, :]
        extended = extended.to(dtype=self.dtype)
        return (1.0 - extended) * torch.finfo(self.dtype).min

    def get_extended_attention_mask(self, attention_mask, input_shape, device=None, dtype=None):
        if attention_mask.dim() == 3:
            extended = attention_mask[:, None, :, :]
        elif attention_mask.dim() == 2:
            extended = attention_mask[:, None, None, :]
        else:
            raise ValueError("Wrong shape for input_ids or attention_mask")
        extended = extended.to(dtype=dtype or self.dtype)
        return (1.0 - extended) * torch.finfo(extended.dtype).min

    if not hasattr(PreTrainedModel, "invert_attention_mask"):
        PreTrainedModel.invert_attention_mask = invert_attention_mask
    if not hasattr(PreTrainedModel, "get_extended_attention_mask"):
        PreTrainedModel.get_extended_attention_mask = get_extended_attention_mask

    def _convert_head_mask_to_5d(self, head_mask, num_hidden_layers):
        if head_mask.dim() == 1:
            head_mask = head_mask.unsqueeze(0).unsqueeze(0).unsqueeze(-1).unsqueeze(-1)
            head_mask = head_mask.expand(num_hidden_layers, -1, -1, -1, -1)
        elif head_mask.dim() == 2:
            head_mask = head_mask.unsqueeze(1).unsqueeze(-1).unsqueeze(-1)
        assert head_mask.dim() == 5, f"head_mask.dim != 5, instead {head_mask.dim()}"
        return head_mask.to(dtype=self.dtype)

    def get_head_mask(self, head_mask, num_hidden_layers, is_attention_chunked=False):
        if head_mask is not None:
            head_mask = self._convert_head_mask_to_5d(head_mask, num_hidden_layers)
            if is_attention_chunked:
                head_mask = head_mask.unsqueeze(-1)
        else:
            head_mask = [None] * num_hidden_layers
        return head_mask

    if not hasattr(PreTrainedModel, "get_head_mask"):
        PreTrainedModel.get_head_mask = get_head_mask
        PreTrainedModel._convert_head_mask_to_5d = _convert_head_mask_to_5d
